import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from langchain_core.messages import SystemMessage

from apps.api.main import create_app
from liteharness.mcp_client import tool_name
from test_agent import scripted_model, tool_delta
from test_mcp import configuration


def chat(client, identifier, text="调查并保存示例"):
    response = client.post("/api/chat", data={"thread_id": identifier, "message": text})
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.text.splitlines() if line.strip()]


class CapabilitiesAPITests(unittest.TestCase):
    def test_skills_plan_mcp_local_tools_and_history_summary(self):
        steps = [{"id": "check", "title": "调查并验证", "status": "running"}]
        turns = [
            [tool_delta("update_task_plan", {"steps": steps}, "plan-start")],
            [tool_delta("read_skill", {"skill_id": "research-library"}, "skill")],
            [tool_delta(tool_name("sample", "echo"), {"value": "SDK integration verified"}, "mcp")],
            [tool_delta("write_file", {"path": "result.md", "content": "SDK integration verified"}, "write")],
            [tool_delta("read_file", {"path": "result.md"}, "read")],
            [tool_delta("update_task_plan", {"steps": [{**steps[0], "status": "done"}]}, "plan-done")],
            [{"content": "已验证并保存。"}],
            [{"content": "摘要后可继续。"}],
        ]
        with TemporaryDirectory() as directory, scripted_model(turns) as (model, requests):
            root = Path(directory)
            turns[3] = [tool_delta("write_file", {"folder": str((root / "workspace").resolve()), "path": "result.md", "content": "SDK integration verified"}, "write")]
            configuration(root)
            shutil.copytree(Path(__file__).resolve().parents[1] / "skills", root / "skills")
            with TestClient(create_app(root, model=model)) as client:
                capabilities = client.get("/api/capabilities").json()
                self.assertEqual(len(capabilities["skills"]), 2)
                self.assertEqual(capabilities["mcp"][0]["status"], "ready")
                self.assertNotIn("PID_FILE", json.dumps(capabilities))
                identifier = client.post("/api/threads").json()["id"]
                result = chat(client, identifier)
                self.assertEqual(result[-1]["type"], "done")
                self.assertEqual(len([event for event in result if event["type"] == "progress"]), 2)
                self.assertEqual(result[-1]["run"]["plan"][0]["status"], "done")
                self.assertEqual((root / "workspace" / "result.md").read_text(), "SDK integration verified")
                for request in requests:
                    self.assertEqual(sum("可用 Skills（任务方法资料）" in str(message["content"]) for message in request["messages"]), 1)
                runtime = client.app.state.runtime
                snapshot = runtime.history_graph.get_state(runtime.config(identifier))
                runtime.previews[identifier] = {"token": "test-preview", "checkpoint": snapshot.config,
                                                "summary": SystemMessage(content="调查任务已经完成。"), "tail": []}
                self.assertEqual(client.post(f"/api/threads/{identifier}/summary/apply", json={"token": "test-preview"}).status_code, 200)
                chat(client, identifier, "继续")
                self.assertTrue(any("可用 Skills（任务方法资料）" in str(message["content"]) for message in requests[-1]["messages"]))
                history = client.get(f"/api/threads/{identifier}/messages").json()["messages"]
                users = [item for item in history if item["role"] == "user"]
                self.assertEqual(users[0]["run"]["plan"][0]["status"], "done")
                self.assertEqual(users[1]["run"]["plan"], [])
            with TestClient(create_app(root, model=model)) as client:
                history = client.get(f"/api/threads/{identifier}/messages").json()["messages"]
                self.assertEqual(next(item for item in history if item["role"] == "user")["run"]["plan"][0]["status"], "done")

    def test_mcp_failure_continues_local_tools_and_unconfirmed_steps_fail(self):
        with TemporaryDirectory() as directory, scripted_model([
            [tool_delta("update_task_plan", {"steps": [{"id": "a", "title": "验证", "status": "running"}]}, "plan")],
            [tool_delta(tool_name("sample", "fail"), {}, "fail")],
            [tool_delta("add_numbers", {"a": 1, "b": 2}, "local")],
            [{"content": "MCP 失败，本地计算可继续。"}],
        ]) as (model, _):
            root = Path(directory)
            configuration(root)
            with TestClient(create_app(root, model=model)) as client:
                identifier = client.post("/api/threads").json()["id"]
                result = chat(client, identifier)
                self.assertEqual(result[-1]["type"], "done")
                self.assertEqual(result[-1]["run"]["plan"][0]["status"], "failed")
                tool_results = [event["message"] for event in result if event["type"] == "tool_end"]
                self.assertEqual(next(item for item in tool_results if item["name"].startswith("mcp_"))["status"], "error")
                self.assertEqual(next(item for item in tool_results if item["name"] == "add_numbers")["content"], "3")
