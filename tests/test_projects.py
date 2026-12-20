import json
import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from apps.api.main import create_app
from apps.api.storage import ThreadStore
from apps.cli.main import chat
from liteharness.memory import MemoryStore, create_memory_tools
from test_agent import scripted_model, tool_delta


class ProjectTests(unittest.TestCase):
    def test_cli_uses_existing_project_without_initializing_runtime_store(self):
        with TemporaryDirectory() as d, scripted_model([
            [{"content": "收到"}],
            [tool_delta("search_memory", {"query": "代码语言"}, "search")], [{"content": "查到了"}],
        ]) as (model, requests):
            root = Path(d)
            (root / "data").mkdir()
            s = ThreadStore(root / "data" / "threads.sqlite")
            try:
                project = s.create_project("CLI 项目")
                t = s.create(project["id"])
                s.reserve(t["id"], "web-running", "Web 正在运行")
                m = MemoryStore(root / "data" / "memory.sqlite")
                m.save("language", "CLI_PROJECT_ONLY", project_id=project["id"])
                m.save("other", "OTHER_PROJECT", project_id="other")
                with patch("builtins.input", side_effect=["你好", "查一下项目的代码语言", "/exit"]), patch("builtins.print"):
                    self.assertEqual(chat(model, env_file=root / ".env", workspace=root / "workspace", project_id=project["id"]), 0)
                self.assertNotIn("CLI_PROJECT_ONLY", str(requests[:-1]))
                self.assertTrue(any(value["role"] == "tool" and "CLI_PROJECT_ONLY" in value["content"] for value in requests[-1]["messages"]))
                self.assertNotIn("OTHER_PROJECT", str(requests))
                self.assertIn("CLI 项目", str(requests))
                self.assertEqual(s.get(t["id"])["active_run_id"], "web-running")
                with self.assertRaisesRegex(ValueError, "项目不存在"):
                    chat(model, env_file=root / ".env", project_id="missing")
            finally:
                s.close()

    def test_legacy_database_migration_preserves_records_and_allows_scoped_keys(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            with closing(sqlite3.connect(root / "memory.sqlite")) as c, c:
                c.execute("CREATE TABLE memories(user_id TEXT,key TEXT,content TEXT,updated_at TEXT,PRIMARY KEY(user_id,key))")
                c.execute("INSERT INTO memories VALUES('local','language','Python','old-time')")
                c.execute("CREATE TABLE memory_settings(user_id TEXT PRIMARY KEY,enabled INTEGER)")
                c.execute("INSERT INTO memory_settings VALUES('local',0)")
            m = MemoryStore(root / "memory.sqlite")
            self.assertFalse(m.enabled())
            self.assertEqual(m.search()[0], {"key": "language", "content": "Python", "updated_at": "old-time", "project_id": None})
            m.save("language", "Java", project_id="a")
            m.save("language", "Rust", project_id="b")
            self.assertEqual(m.search(project_id="a")[0]["content"], "Java")
            self.assertTrue(m.delete("language", project_id="a"))
            self.assertEqual(m.search()[0]["content"], "Python")
            self.assertEqual(MemoryStore(root / "memory.sqlite").search(project_id="b")[0]["content"], "Rust")
            with closing(sqlite3.connect(root / "threads.sqlite")) as c, c:
                c.execute("CREATE TABLE threads(id TEXT PRIMARY KEY,title TEXT,created_at TEXT,updated_at TEXT,status TEXT DEFAULT 'idle',active_run_id TEXT)")
                c.execute("INSERT INTO threads(id,title,created_at,updated_at) VALUES('old','旧会话','x','x')")
            s = ThreadStore(root / "threads.sqlite")
            try:
                self.assertEqual(s.get("old")["project_id"], "default")
                self.assertEqual(s.get("old")["title"], "旧会话")
                self.assertFalse(s.get("old")["pinned"])
                self.assertTrue(s.set_pinned("old", True)["pinned"])
            finally:
                s.close()
            s = ThreadStore(root / "threads.sqlite")
            try:
                self.assertTrue(s.get("old")["pinned"])
                self.assertFalse(s.set_pinned("old", False)["pinned"])
            finally:
                s.close()

    def test_thread_pin_api(self):
        with TemporaryDirectory() as d, scripted_model([]) as (model, _):
            with TestClient(create_app(Path(d), model=model)) as client:
                thread = client.post("/api/threads").json()
                self.assertFalse(thread["pinned"])
                url = f"/api/threads/{thread['id']}/pin"
                self.assertTrue(client.put(url, json={"pinned": True}).json()["pinned"])
                self.assertTrue(client.get("/api/threads").json()[0]["pinned"])
                self.assertFalse(client.put(url, json={"pinned": False}).json()["pinned"])
                self.assertEqual(client.put("/api/threads/missing/pin", json={"pinned": True}).status_code, 404)

    def test_memory_search_isolates_projects_with_global_fallback(self):
        with TemporaryDirectory() as d:
            m = MemoryStore(Path(d) / "memory.sqlite")
            m.save("language", "Python")
            m.save("style", "简洁")
            m.save("language", "Java", project_id="a")
            m.save("secret", "项目 B 的内容", project_id="b")
            search = next(tool for tool in create_memory_tools(m, "你好", project_id="a") if tool.name == "search_memory")
            values = search.invoke({})
            self.assertCountEqual([value["content"] for value in values], ["Python", "Java", "简洁"])
            m.save("global", "通用")
            m.delete("language", project_id="a")
            self.assertEqual(m.search("language")[0]["content"], "Python")
            self.assertFalse(m.search("language", project_id="a"))

    def test_projects_threads_filters_move_and_restart(self):
        with TemporaryDirectory() as d, scripted_model([]) as (model, _):
            root = Path(d)
            with TestClient(create_app(root, model=model)) as client:
                a = client.post("/api/projects", json={"name": "  项目 A  "}).json()
                b = client.post("/api/projects", json={"name": "项目 B"}).json()
                self.assertEqual(a["name"], "项目 A")
                self.assertEqual(client.post("/api/projects", json={"name": "  "}).status_code, 422)
                t = client.post("/api/threads", json={"project_id": a["id"]}).json()
                old = client.post("/api/threads").json()
                self.assertEqual(t["project_id"], a["id"])
                self.assertEqual(old["project_id"], "default")
                self.assertEqual([x["id"] for x in client.get("/api/threads", params={"project_id": a["id"]}).json()], [t["id"]])
                self.assertEqual([x["id"] for x in client.get("/api/threads?unassigned=true").json()], [old["id"]])
                self.assertEqual(client.post("/api/threads", json={"project_id": "missing"}).status_code, 404)
                self.assertEqual(client.patch(f"/api/threads/{t['id']}", json={"project_id": "missing", "title": "bad"}).status_code, 404)
                runtime = client.app.state.runtime
                runtime.previews[t["id"]] = {"token": "stale"}
                moved = client.patch(f"/api/threads/{t['id']}", json={"project_id": b["id"], "title": "新名字"}).json()
                self.assertEqual(moved["project_id"], b["id"])
                self.assertNotIn(t["id"], runtime.previews)
                runtime.store.reserve(t["id"], "snapshot", "测试")
                runtime.store.finish(t["id"], "snapshot", "failed")
                self.assertEqual(client.patch(f"/api/threads/{t['id']}", json={"project_id": a["id"]}).status_code, 409)
                self.assertEqual(runtime.store.run("snapshot")["project_id"], b["id"])
                self.assertEqual(client.get(f"/api/threads/{t['id']}/export").json()["thread"]["project_id"], b["id"])
                self.assertEqual(client.patch(f"/api/projects/{b['id']}", json={"name": "B 已改名"}).status_code, 200)
            with TestClient(create_app(root, model=model)) as client:
                self.assertEqual(len(client.get("/api/projects").json()), 3)
                restored = next(x for x in client.get("/api/threads").json() if x["id"] == t["id"])
                self.assertEqual(restored["project_id"], b["id"])
                self.assertTrue(restored["project_locked"])
                self.assertEqual(client.patch(f"/api/threads/{t['id']}", json={"project_id": None}).status_code, 409)

    def test_chat_memory_scope_and_api_crud(self):
        turns = [[tool_delta("save_memory", {"key": "language", "content": "Java", "scope": "project", "evidence": "请记住 Java"}, "save")], [{"content": "已保存"}], [{"content": "回答"}], [{"content": "回答"}]]
        with TemporaryDirectory() as d, scripted_model(turns) as (model, requests):
            with TestClient(create_app(Path(d), model=model)) as client:
                a = client.post("/api/projects", json={"name": "项目 A"}).json()["id"]
                b = client.post("/api/projects", json={"name": "项目 B"}).json()["id"]
                client.put("/api/memories/language", json={"content": "Python"})
                client.put("/api/memories/private", params={"project_id": b}, json={"content": "B_PRIVATE"})
                t = client.post("/api/threads", json={"project_id": a}).json()["id"]
                events = client.post("/api/chat", data={"thread_id": t, "message": "请记住 Java"}).text
                self.assertEqual(json.loads(events.splitlines()[-1])["type"], "done")
                self.assertEqual(client.get("/api/memories", params={"project_id": a}).json()[0]["content"], "Java")
                self.assertEqual(client.get("/api/memories").json()[0]["content"], "Python")
                self.assertIn("项目 A", str(requests[0]))
                self.assertNotIn("B_PRIVATE", str(requests))
                self.assertEqual(json.loads(events.splitlines()[0])["run"]["project_id"], a)
                context = client.get(f"/api/threads/{t}/context").json()
                self.assertEqual(context["project_id"], a)
                self.assertEqual(client.get("/api/context", params={"project_id": b}).json()["project_id"], b)
                self.assertEqual(client.get("/api/memories?project_id=missing").status_code, 404)
                memory_id = client.get("/api/memories", params={"project_id": a}).json()[0]["id"]
                self.assertTrue(client.delete(f"/api/memories/{memory_id}", params={"project_id": a}).json()["deleted"])
                self.assertEqual(len(client.get("/api/memories").json()), 1)


if __name__ == "__main__":
    unittest.main()
