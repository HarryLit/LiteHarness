import json
import threading
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from apps.cli.main import chat
from liteharness.commands import CommandCatalog
from liteharness.subagents import DelegationBudget, completed_history, delegation_tools
from test_agent import scripted_model, tool_delta


def invoke(delegate, *tasks):
    message = delegate.invoke({"type": "tool_call", "name": delegate.name, "id": "parent-call", "args": {"tasks": list(tasks)}})
    return json.loads(message.content)["tasks"]


class DelegationTests(unittest.TestCase):
    def test_parallel_delegation_shares_budget_and_preserves_order(self):
        barrier = threading.Barrier(2)
        progress = []

        def execute(mode, message, layer):
            barrier.wait(3)
            self.assertEqual((mode, layer), ("spawn", 2))
            if message.text == "fail":
                raise ValueError("test failure")
            return {"status": "complete", "answer": message.text}

        budget = DelegationBudget()
        delegate = delegation_tools(execute, budget=budget,
            publish=lambda _, items: progress.append(items))[-1]
        first, second = invoke(delegate, "read", "fail")
        self.assertEqual(first["answer"], "read")
        self.assertEqual(second["status"], "failed")
        self.assertEqual([task["status"] for task in progress[-1]], ["complete", "failed"])
        invoke(delegate, "read", "fail")
        with self.assertRaisesRegex(ValueError, "还剩 0"):
            invoke(delegate, "extra")

    def test_both_creation_modes_enforce_three_layers(self):
        def execute(mode, message, layer):
            return {"status": "complete", "answer": message.text}

        for layer in (2, 3):
            for delegate in delegation_tools(execute, layer=layer)[:2]:
                call = {"type": "tool_call", "name": delegate.name, "id": "child", "args": {"task": "work"}}
                if layer == 2:
                    result = json.loads(delegate.invoke(call).content)["tasks"][0]
                    self.assertEqual(result["layer"], 3)
                else:
                    with self.assertRaisesRegex(ValueError, "最多三层"):
                        delegate.invoke(call)

    def test_fork_history_ends_at_last_completed_round(self):
        messages = [
            SystemMessage(content="system"), HumanMessage(content="old"),
            AIMessage(content="answered"), HumanMessage(content="interrupted"),
            AIMessage(content="partial", response_metadata={"run_status": "cancelled"}),
            HumanMessage(content="current"),
        ]
        seed = completed_history(messages)
        self.assertEqual([message.text for message in seed], ["system", "old", "answered"])
        self.assertIsNot(seed[1], messages[1])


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
        with TemporaryDirectory() as directory:
            root = Path(directory)
            workspace = root / "workspace"
            env_file = root / ".env"
            env_file.write_text("MODEL_MAX_CONCURRENT_REQUESTS=1\n", encoding="utf-8")
            turns = [
                [tool_delta("delegate_task", {"tasks": ["整理安装文档"]}, "child")],
                [tool_delta("spawn_agent", {"task": "写入安装文档"}, "grandchild")],
                [tool_delta("write_file", {"folder": str(workspace), "path": "install.md", "content": "安装说明"}, "write")],
                [{"content": "已写入安装文档"}], [{"content": "安装文档结论"}], [{"content": "已汇总"}],
            ]
            output = StringIO()
            with scripted_model(turns) as (model, requests), (
                patch("builtins.input", side_effect=["委派调研", "/exit"])
            ), redirect_stdout(output):
                self.assertEqual(chat(model, workspace=workspace, env_file=env_file), 0)
            self.assertIn("[子任务]", output.getvalue())
            self.assertIn("已汇总", output.getvalue())
            self.assertEqual((workspace / "install.md").read_text(encoding="utf-8"), "安装说明")
            records = [json.loads(path.read_text(encoding="utf-8")) for path in (workspace / ".history" / "agents").glob("*.json")]
            self.assertCountEqual([record["layer"] for record in records], [2, 3])
            self.assertEqual(requests[1]["messages"][-1]["content"], "整理安装文档")
            self.assertNotIn("委派调研", str(requests[1]["messages"]))
