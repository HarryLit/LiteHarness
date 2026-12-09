import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from fastapi.testclient import TestClient
from apps.api.main import create_app
from test_agent import scripted_model


class GlobalSearchTests(unittest.TestCase):
    def test_search_all_projects_titles_and_chat_text_deduplicated(self):
        with TemporaryDirectory() as d, scripted_model([]) as (model, _):
            with TestClient(create_app(Path(d), model=model)) as client:
                project = client.post("/api/projects", json={"name":"search-project"}).json()
                first = client.post("/api/threads").json()
                second = client.post("/api/threads", json={"project_id":project["id"]}).json()
                runtime = client.app.state.runtime
                runtime.store.rename(first["id"], "标题专属关键词")
                runtime.archive.append(second["id"], [
                    {"id":"m1", "role":"user", "content":"正文隐藏关键词 %_"},
                    {"id":"m2", "role":"assistant", "content":"又一次正文隐藏关键词 %_ AI正文独有词", "thinking":"思考私有词", "tool_calls":[{"args":{"text":"调用参数私有词"}}]},
                    {"id":"m3", "role":"tool", "content":"工具内部私有词"},
                    {"id":"m4", "role":"system", "content":"系统提示私有词"},
                    {"id":"m5", "role":"compact", "content":"压缩摘要私有词"},
                ])
                self.assertEqual(client.get("/api/search/threads", params={"q":"专属关键词"}).json()["items"][0]["thread"]["id"], first["id"])
                results = client.get("/api/search/threads", params={"q":"隐藏关键词"}).json()["items"]
                self.assertEqual(len(results), 1)
                self.assertEqual(results[0]["thread"]["project_id"], project["id"])
                self.assertIn("又一次", results[0]["preview"])
                self.assertEqual(len(client.get("/api/search/threads", params={"q":"%_"}).json()["items"]), 1)
                for keyword in ("工具内部私有词", "思考私有词", "调用参数私有词", "系统提示私有词", "压缩摘要私有词"):
                    self.assertEqual(client.get("/api/search/threads", params={"q":keyword}).json()["items"], [])
                ai_results = client.get("/api/search/threads", params={"q":"AI正文独有词"}).json()["items"]
                self.assertEqual(ai_results[0]["thread"]["id"], second["id"])
                self.assertEqual(len(client.get("/api/search/threads").json()["items"]), 2)
                client.delete(f"/api/threads/{second['id']}")
                self.assertEqual(client.get("/api/search/threads", params={"q":"隐藏关键词"}).json()["items"], [])
