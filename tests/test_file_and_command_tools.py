import codecs
import contextlib
import io
import json
import os
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from langchain_core.messages import HumanMessage, ToolMessage

from apps.cli.main import stream_agent_reply
from liteharness.graph import create_agent_graph
from liteharness.tools import get_tools
from liteharness.tools.command_output import read_output
from test_agent import scripted_model, tool_delta


class CommandOutputTests(unittest.TestCase):
    def test_unicode_boms_and_byte_order(self):
        message = "中文\r\n"
        for encoding in ("utf-8", "utf-8-sig", "utf-16-le", "utf-16-be", "utf-16", "utf-32"):
            with self.subTest(encoding=encoding):
                self.assertEqual(read_output(io.BytesIO(message.encode(encoding))), (message, False))
        # 一个零字节不足以把本来有效的 UTF-8 当作 UTF-16。
        self.assertEqual(read_output(io.BytesIO(b"abc\x00def")), ("abc\x00def", False))

    def test_windows_code_page_fallback_and_gbk_truncation(self):
        with patch("liteharness.tools.command_output._windows_code_pages", return_value=(0, 936, 936)):
            self.assertEqual(read_output(io.BytesIO("中文".encode("gbk"))), ("中文", False))
            self.check_truncated_output("gbk", 7999, "中")

    def test_utf8_and_utf16_truncation_at_character_boundaries(self):
        self.check_truncated_output("utf-8", 7999, "🙂")
        self.check_truncated_output("utf-16-le", 3999, "🙂")
        self.check_truncated_output("utf-16-be", 3998, "🙂", codecs.BOM_UTF16_BE)

    def test_bomless_utf16_can_be_recognized_from_output_tail(self):
        output = io.BytesIO(("文" * 9000 + "\r\n").encode("utf-16-le"))
        text, truncated = read_output(output)
        self.assertTrue(truncated)
        self.assertEqual(text, "文" * 4000 + "\n...[输出已截断]...\n" + "文" * 3998 + "\r\n")

    def check_truncated_output(self, encoding, prefix_length, cut_character, bom=b""):
        head = "x" * prefix_length
        tail = "y" * (7999 if encoding in {"utf-8", "gbk"} else 3999)
        text = head + cut_character + "文" * 9000 + cut_character + tail
        output = io.BytesIO(bom + text.encode(encoding))
        self.assertEqual(read_output(output), (head + "\n...[输出已截断]...\n" + tail, True))

    def test_unrecognized_output_preserves_readable_utf8(self):
        with patch("liteharness.tools.command_output._windows_code_pages", return_value=()):
            self.assertEqual(
                read_output(io.BytesIO("中文".encode() + b"\xff A")), ("中文\ufffd A", False),
            )


class FileAndCommandTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.workspace = Path(self.directory.name).resolve()
        self.tools = {tool.name: tool for tool in get_tools(self.workspace)}

    def invoke(self, name, **arguments):
        return self.tools[name].invoke(arguments)

    def test_file_write_read_and_list(self):
        self.invoke("write_file", path="nested/中文.txt", content="第一行\r\n第二行\r\n第三行")
        result = self.invoke("read_file", path="nested/中文.txt", start_line=2, end_line=2)
        self.assertEqual(result["content"], "第二行\r\n")
        self.assertEqual(result["end_line"], 2)
        self.assertTrue(result["truncated"])
        listing = self.invoke("list_directory", path="nested")
        self.assertEqual(listing["entries"], [{"name": "中文.txt", "type": "file"}])
        self.invoke("write_file", path="nested/中文.txt", content="覆盖后的正文")
        self.assertEqual(self.invoke("read_file", path="nested/中文.txt")["content"], "覆盖后的正文")

    def test_read_truncation_and_invalid_ranges(self):
        self.invoke("write_file", path="long.txt", content="x" * 21000)
        result = self.invoke("read_file", path="long.txt")
        self.assertEqual(len(result["content"]), 20000)
        self.assertTrue(result["truncated"])
        self.assertEqual(len(self.invoke("read_file", path="long.txt", max_chars=22000)["content"]), 21000)
        with self.assertRaises(ValueError):
            self.invoke("read_file", path="long.txt", start_line=0)
        with self.assertRaises(FileNotFoundError):
            self.invoke("read_file", path="missing.txt")

    def test_replace_requires_exact_count_and_preserves_newlines(self):
        self.invoke("write_file", path="data.txt", content="a\r\na\r\n")
        with self.assertRaises(ValueError):
            self.invoke("replace_text", path="data.txt", old_text="a", new_text="b")
        self.assertEqual((self.workspace / "data.txt").read_bytes(), b"a\r\na\r\n")
        result = self.invoke("replace_text", path="data.txt", old_text="a", new_text="b", expected_count=2)
        self.assertEqual(result["replacements"], 2)
        self.assertEqual((self.workspace / "data.txt").read_bytes(), b"b\r\nb\r\n")

    def test_search_returns_line_numbers_and_skips_binary_and_dependencies(self):
        self.invoke("write_file", path="nested/code.py", content="a\n目标内容\n目标内容\n")
        self.invoke("write_file", path=".venv/ignore.txt", content="目标内容")
        (self.workspace / "binary.bin").write_bytes(b"\xff\xfe")
        result = self.invoke("search_text", query="目标内容")
        self.assertEqual([match["line"] for match in result["matches"]], [2, 3])
        self.assertEqual(result["skipped_files"], [str(self.workspace / "binary.bin")])
        limited = self.invoke("search_text", query="目标内容", max_results=1)
        self.assertEqual(len(limited["matches"]), 1)
        self.assertTrue(limited["truncated"])

    def test_python_uses_current_interpreter_and_working_directory(self):
        result = self.invoke("run_command", command=["python", "-c", "import os,sys; print(sys.executable); print(os.getcwd()); print('中文输出')"])
        self.assertEqual(result["returncode"], 0)
        self.assertEqual(result["command"][0], sys.executable)
        self.assertEqual(Path(result["stdout"].splitlines()[1]), self.workspace)
        self.assertIn("中文输出", result["stdout"])
        self.assertFalse(result["timed_out"])

    def test_command_returns_exit_code_and_stderr(self):
        result = self.invoke("run_command", command=["python", "-c", "import sys; print('失败原因',file=sys.stderr); sys.exit(7)"])
        self.assertEqual(result["returncode"], 7)
        self.assertIn("失败原因", result["stderr"])
        self.assertFalse(result["timed_out"])

    @unittest.skipUnless(sys.platform == "win32", "requires Windows CMD")
    def test_cmd_preserves_quoted_paths_in_command(self):
        for name in ("parsed", "parsed versions & archive"):
            directory = self.workspace / name
            directory.mkdir()
            (directory / "sample.jsonl").touch()
            for command in (
                ["cmd", "/c", f'dir /b "{directory}"'],
                ["cmd.exe", "/d", "/C", "dir", "/b", f'"{directory}"'],
                [os.environ.get("ComSpec", "cmd.exe"), "/d", "/c", "dir", "/b", str(directory)],
            ):
                with self.subTest(command=command):
                    result = self.invoke("run_command", command=command)
                    self.assertEqual(result["command"], command)
                    self.assertEqual(result["returncode"], 0, result)
                    self.assertEqual(result["stdout"].strip(), "sample.jsonl")

    def test_command_decodes_stdout_and_stderr_independently(self):
        stdout = "标准输出\n".encode("utf-8")
        stderr = "错误输出\r\n".encode("utf-16-le")
        result = self.invoke("run_command", command=[
            "python", "-c",
            f"import sys; sys.stdout.buffer.write({stdout!r}); sys.stderr.buffer.write({stderr!r})",
        ])
        self.assertEqual(result["stdout"], "标准输出\n")
        self.assertEqual(result["stderr"], "错误输出\r\n")

    def test_command_truncates_output_and_preserves_error_tail(self):
        result = self.invoke("run_command", command=["python", "-c", "import sys; print('x'*20000); print('y'*20000+'ERROR_TAIL',file=sys.stderr)"])
        self.assertTrue(result["stdout_truncated"])
        self.assertTrue(result["stderr_truncated"])
        self.assertLess(len(result["stdout"]), 17000)
        self.assertIn("ERROR_TAIL", result["stderr"])

    def test_command_timeout_stops_child_process(self):
        child = "import time; from pathlib import Path; time.sleep(1.5); Path('child_finished').write_text('done')"
        parent = f"import subprocess,sys,time; subprocess.Popen([sys.executable,'-c',{child!r}]); print('started',flush=True); time.sleep(30)"
        start = time.monotonic()
        result = self.invoke("run_command", command=["python", "-c", parent], timeout_seconds=0.5)
        self.assertTrue(result["timed_out"])
        self.assertIn("started", result["stdout"])
        self.assertLess(time.monotonic() - start, 8)
        time.sleep(1.7)
        self.assertFalse((self.workspace / "child_finished").exists())


class CodingAgentTests(unittest.TestCase):
    def test_create_csv_summary_and_run(self):
        script = (
            "import csv, json\n"
            "from pathlib import Path\n"
            "totals = {}\n"
            "with open('sales.csv', encoding='utf-8', newline='') as file:\n"
            "    for row in csv.DictReader(file):\n"
            "        category = row['category']\n"
            "        totals[category] = totals.get(category, 0) + int(row['amount'])\n"
            "Path('summary.json').write_text(json.dumps(totals), encoding='utf-8')\n"
            "print(totals)\n"
        )
        with TemporaryDirectory() as directory, scripted_model([
            [tool_delta("write_file", {"path": "sales.csv", "content": "category,amount\nfruit,10\nbook,7\nfruit,4\n"}, "csv")],
            [tool_delta("write_file", {"path": "summary.py", "content": script}, "script")],
            [tool_delta("run_command", {"command": ["python", "summary.py"]}, "run")],
            [tool_delta("read_file", {"path": "summary.json"}, "verify")],
            [{"content": "已生成汇总，fruit=14，book=7。"}],
        ]) as (model, requests):
            workspace = Path(directory)
            with contextlib.redirect_stdout(io.StringIO()):
                messages = stream_agent_reply(create_agent_graph(model, get_tools(workspace)), [HumanMessage(content="把CSV按类别汇总成JSON并运行脚本")], 20)
            self.assertEqual(json.loads((workspace / "summary.json").read_text()), {"fruit": 14, "book": 7})
            result = next(message for message in messages if isinstance(message, ToolMessage) and message.tool_call_id == "run")
            self.assertEqual(json.loads(result.content)["returncode"], 0)
            self.assertIn("fruit=14", messages[-1].text)

    def test_run_read_error_repair_and_rerun(self):
        with TemporaryDirectory() as directory, scripted_model([
            [tool_delta("read_file", {"path": "broken.py"}, "read")],
            [tool_delta("run_command", {"command": ["python", "broken.py"]}, "broken")],
            [tool_delta("replace_text", {"path": "broken.py", "old_text": "print(totla)", "new_text": "print(total)"}, "fix")],
            [tool_delta("run_command", {"command": ["python", "broken.py"]}, "rerun")],
            [{"content": "已修复变量名并重新运行，输出6。"}],
        ]) as (model, requests):
            workspace = Path(directory)
            (workspace / "broken.py").write_text("total = sum([1, 2, 3])\nprint(totla)\n", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                messages = stream_agent_reply(create_agent_graph(model, get_tools(workspace)), [HumanMessage(content="运行并修复broken.py")], 20)
            results = {message.tool_call_id: json.loads(message.content) for message in messages if isinstance(message, ToolMessage)}
            self.assertNotEqual(results["broken"]["returncode"], 0)
            self.assertIn("NameError", results["broken"]["stderr"])
            self.assertEqual(results["rerun"]["returncode"], 0)
            self.assertEqual(results["rerun"]["stdout"].strip(), "6")
            self.assertIn("NameError", requests[2]["messages"][-1]["content"])
            self.assertIn("print(total)", (workspace / "broken.py").read_text())


if __name__ == "__main__":
    unittest.main()
