import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
from langchain_core.tools import ToolException

from apps.api.main import create_app
from liteharness.memory import MemoryStore, create_memory_tools
from test_agent import scripted_model, tool_delta


class MemorySettingsTests(unittest.TestCase):
    def test_disabled_memory_blocks_existing_tools_but_keeps_records(self):
        with TemporaryDirectory() as directory:
            store = MemoryStore(Path(directory) / "memory.sqlite")
            store.save("language", "Python")
            tools = create_memory_tools(store, "请记住 Java，忘记旧偏好")
            search = next(tool for tool in tools if tool.name == "search_memory")
            self.assertEqual(search.invoke({})[0]["content"], "Python")
            store.set_enabled(False)
            arguments = {
                "save_memory": {"key": "language", "content": "Java", "scope": "global", "evidence": "请记住 Java"},
                "search_memory": {},
                "delete_memory": {"key": "language", "scope": "global", "evidence": "忘记旧偏好"},
                "propose_memory": {"evidence": "请记住 Java", "scope": "global", "category": "preference"},
            }
            for tool in tools:
                with self.subTest(tool=tool.name), self.assertRaisesRegex(ToolException, "长期记忆已关闭"):
                    tool.invoke(arguments[tool.name])
            self.assertEqual(store.search()[0]["content"], "Python")
            store.set_enabled(True)
            self.assertEqual(search.invoke({})[0]["content"], "Python")

    def test_api_settings_survive_restart_and_apply_to_next_model_call(self):
        with TemporaryDirectory() as directory, scripted_model([
            [{"content": "收到"}], [{"content": "继续"}],
            [tool_delta("search_memory", {"query": "Zig"}, "memory-search")], [{"content": "查到了"}],
            [{"content": "继续聊天"}],
        ]) as (model, requests):
            root = Path(directory)
            with TestClient(create_app(root, model=model)) as client:
                self.assertEqual(client.get("/api/memory/settings").json(), {"enabled": True})
                saved = client.put("/api/memories/language", json={"content": "固定使用 Zig 示例"}).json()
                self.assertEqual(saved["core_kind"], "manual")
                self.assertEqual(client.put(f"/api/memory/facts/{saved['id']}/pin", json={"pinned": False}).status_code, 422)
                self.assertEqual(client.put("/api/memory/settings", json={"enabled": False}).json(), {"enabled": False})
                identifier = client.post("/api/threads").json()["id"]
                client.post("/api/chat", data={"thread_id": identifier, "message": "写代码"})
                self.assertNotIn("search_memory", {tool["function"]["name"] for tool in requests[-1]["tools"]})
            with TestClient(create_app(root, model=model)) as client:
                self.assertFalse(client.get("/api/memory/settings").json()["enabled"])
                self.assertEqual(client.get("/api/memories").json()[0]["content"], "固定使用 Zig 示例")
                client.put("/api/memory/settings", json={"enabled": True})
                memory = client.app.state.runtime.memory
                with patch.object(memory, "search", wraps=memory.search) as search:
                    client.post("/api/chat", data={"thread_id": identifier, "message": "继续"})
                    search.assert_not_called()
                    client.post("/api/chat", data={"thread_id": identifier, "message": "查一下我记过的语言"})
                    search.assert_called_once_with("Zig", project_id=None, include_global=True)
                prompts = [next(m["content"] for m in request["messages"] if m["role"] == "system") for request in requests]
                self.assertNotIn("固定使用 Zig 示例", prompts[0])
                self.assertTrue(all(prompt == prompts[1] for prompt in prompts[1:]))
                self.assertIn("固定使用 Zig 示例", prompts[1])
                self.assertTrue(any(m["role"] == "tool" and "固定使用 Zig 示例" in m["content"] for m in requests[-1]["messages"]))
                client.put("/api/memory/settings", json={"enabled": False})
                client.post("/api/chat", data={"thread_id": identifier, "message": "继续聊天"})
                self.assertNotIn("固定使用 Zig 示例", str(requests[-1]["messages"]))
                archived = client.get(f"/api/threads/{identifier}/messages").json()["messages"]
                self.assertTrue(any(m["role"] == "tool" and "固定使用 Zig 示例" in m["content"] for m in archived))
