import json
import threading
import unittest
from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from langchain_core.messages import AIMessage, ToolMessage

from apps.cli.main import chat
from liteharness.commands import CommandCatalog
from liteharness.model_calls import ModelCallRunner
from liteharness.subagents import delegation_tool
from liteharness.tools.filesystem import create_file_tools
from test_agent import scripted_model, tool_delta


def invoke(delegate, *tasks):
    message = delegate.invoke({"type": "tool_call", "name": delegate.name, "id": "parent-call", "args": {"tasks": list(tasks)}})
    return json.loads(message.content)["tasks"]


class DelegationTests(unittest.TestCase):
    def test_parallel_workers_keep_independent_history_and_allow_partial_failure(self):
        barrier = threading.Barrier(2)
        captured = []

        class Model:
            def bind_tools(self, tools):
                self.names = {tool.name for tool in tools}
                return self

            def invoke(self, messages):
                if isinstance(messages[-1], ToolMessage):
                    assert "installation marker" in messages[-1].text
                    return AIMessage(content="Read install.txt:1")
                captured.append(messages[-1].text)
                barrier.wait(3)
                if messages[-1].text == "fail":
                    raise ValueError("test failure")
                return AIMessage(content="", tool_calls=[{
                    "name": "read_file", "args": {"path": "install.txt"}, "id": "read",
                }])

        with TemporaryDirectory() as directory, closing(ModelCallRunner(2)) as runner:
            folder = Path(directory)
            (folder / "install.txt").write_text("installation marker", encoding="utf-8")
            model = Model()
            progress = []
            delegate = delegation_tool(model, create_file_tools(folder, [str(folder)]), runner,
                                       publish=lambda identifier, items: progress.append((identifier, items)))
            with self.assertLogs("liteharness.subagents", level="ERROR"):
                first, second = invoke(delegate, "read", "fail")
            self.assertEqual(model.names, {"read_file", "search_text", "list_directory"})
            self.assertCountEqual(captured, ["read", "fail"])
            self.assertEqual(first["answer"], "Read install.txt:1")
            self.assertEqual(second["status"], "failed")
            self.assertNotEqual(first["task_id"], second["task_id"])
            self.assertEqual(progress[-1][0], "parent-call")
            self.assertEqual([child["status"] for child in progress[-1][1]], ["complete", "failed"])
            with self.assertLogs("liteharness.subagents", level="ERROR"):
                invoke(delegate, "read", "fail")
            with self.assertRaisesRegex(ValueError, "还剩 0"):
                invoke(delegate, "extra")

    def test_cancellation_and_deadline_stop_waiting_before_tool_execution(self):
        for cancel_parent in (False, True):
            with self.subTest(cancel_parent=cancel_parent), closing(ModelCallRunner(1)) as runner:
                stop, release = threading.Event(), threading.Event()

                class SlowModel:
                    def bind_tools(self, tools):
                        return self

                    def invoke(self, messages):
                        if cancel_parent:
                            stop.set()
                        release.wait(3)
                        raise AssertionError("late response")

                delegate = delegation_tool(SlowModel(), [], runner, should_stop=stop.is_set, timeout=0.12)
                try:
                    result = invoke(delegate, "等待中的任务")
                    self.assertEqual(result[0]["status"], "cancelled" if cancel_parent else "timeout")
                    self.assertTrue(runner.workers)
                finally:
                    release.set()


class CommandTests(unittest.TestCase):
    def test_cli_compact_archives_and_applies_without_confirmation(self):
        with TemporaryDirectory() as directory, scripted_model([
            [{"content": "第一条回复"}], [{"content": "第二条回复"}],
            [{"content": "压缩后的测试摘要"}], [{"content": "继续对话"}],
        ]) as (model, requests):
            root = Path(directory)
            workspace = root / "workspace"
            output = StringIO()
            with patch("builtins.input", side_effect=["第一条消息", "第二条消息", "/compact", "继续", "/exit"]), redirect_stdout(output):
                self.assertEqual(chat(model, workspace=workspace, env_file=root / ".env"), 0)
            self.assertIn("已应用摘要", output.getvalue())
            [archive] = list((workspace / ".history").glob("*.json"))
            self.assertIn("第一条消息", archive.read_text(encoding="utf-8"))
            self.assertIn("压缩后的测试摘要", requests[-1]["messages"][0]["content"])
            self.assertNotIn("第一条消息", str(requests[-1]["messages"]))

    def test_template_collision_and_exact_dispatch(self):
        with TemporaryDirectory() as directory:
            templates = Path(directory)
            source = "---\ndescription: 检查主题\nparameters: [topic]\n---\n检查 {{topic}}"
            (templates / "review.md").write_text(source, encoding="utf-8")
            (templates / "new.md").write_text(source, encoding="utf-8")
            with self.assertLogs("liteharness.commands", level="WARNING"):
                commands = CommandCatalog(templates)
            self.assertIn("exit", [item["name"] for item in commands.list("cli")])
            self.assertEqual(commands.resolve("/exit", "web")["kind"], "unknown")
            self.assertEqual(commands.resolve("/new", "web")["kind"], "builtin")
            self.assertEqual(commands.resolve("/var/log/file", "web")["kind"], "text")
            self.assertEqual(commands.resolve('/review {"topic":"{{topic}}"}', "web")["text"], "检查 {{topic}}")
            with self.assertRaises(ValueError):
                commands.resolve('/review {"extra":"test"}', "web")
            with self.assertRaises(ValueError):
                commands.resolve("/new x", "web")

    def test_cli_dispatch_expands_template_and_unknown_can_send_raw(self):
        inputs = ["/help", "/new", "/bad", "n", "/bad", "y", '/note {"topic":"日志"}', "/exit"]
        with TemporaryDirectory() as directory, scripted_model([[{"content": "一"}], [{"content": "二"}]]) as (model, requests):
            root = Path(directory)
            (root / "commands").mkdir()
            (root / "commands" / "note.md").write_text("---\ndescription: 整理\nparameters: [topic]\n---\n整理 {{topic}}", encoding="utf-8")
            output = StringIO()
            with patch("builtins.input", side_effect=inputs), redirect_stdout(output):
                self.assertEqual(chat(model, workspace=root / "workspace", env_file=root / ".env"), 0)
            self.assertIn("/compact", output.getvalue())
            self.assertEqual([request["messages"][-1]["content"] for request in requests], ["/bad", "整理 日志"])

    def test_cli_delegates_via_tool_and_uses_result(self):
        with TemporaryDirectory() as directory, scripted_model([
            [tool_delta("delegate_task", {"tasks": ["查看安装文档"]}, "child")],
            [{"content": "安装文档结论"}], [{"content": "已汇总"}],
        ]) as (model, requests):
            root = Path(directory)
            output = StringIO()
            with patch("builtins.input", side_effect=["委派调研", "/exit"]), redirect_stdout(output):
                self.assertEqual(chat(model, workspace=root / "workspace", env_file=root / ".env"), 0)
            self.assertIn("[子任务]", output.getvalue())
            self.assertIn("已汇总", output.getvalue())
            self.assertEqual(requests[1]["messages"][-1]["content"], "查看安装文档")
            self.assertNotIn("委派调研", str(requests[1]["messages"]))
