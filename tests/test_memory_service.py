import json
import sqlite3
import threading
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from langchain_core.tools import ToolException
from fastapi.testclient import TestClient

from liteharness.memory import MemoryStore, create_memory_tools
from liteharness.memory_service import MemoryService
from liteharness.memory_backend import MemoryUnavailable
from memory_fakes import FakeMem0, intent_router, no_intent
from test_agent import scripted_model, tool_delta
from apps.api.main import create_app


def save_intent(content, scope="global", category="preference", verbatim=True):
    return {"operations": [{"action": "save", "scope": scope, "content": content, "category": category, "verbatim": verbatim}]}


class MemoryServiceTests(unittest.TestCase):
    def service(self, root, intents=None):
        result = MemoryService(root, backend=FakeMem0(root), router=intent_router(intents) if intents is not None else no_intent, start_worker=False)
        self.addCleanup(result.close)
        return result

    def test_chat_retrieval_promotes_on_distinct_days_and_decays_without_rewriting_mem0(self):
        with TemporaryDirectory() as directory:
            service = self.service(Path(directory))
            result = service.apply_chat_memory(action="save", request_text="请记住用 pytest", evidence="请记住用 pytest",
                                               scope="global", key="test_runner", content="使用 pytest")["memory"]
            self.assertIsNone(result["core_kind"])
            start = datetime(2026, 12, 7, tzinfo=timezone.utc)
            with patch("liteharness.memory_service.datetime", wraps=datetime) as clock:
                clock.now.return_value = start
                for run in range(4):
                    service.search_for_chat("pytest", run_id=f"day1-{run}")
                clock.now.return_value = start + timedelta(days=1)
                self.assertIsNone(service.search_for_chat("pytest", run_id="day1-0")[0]["core_kind"])
                self.assertIsNone(service.search_for_chat("pytest", run_id="day2")[0]["core_kind"])
                clock.now.return_value = start + timedelta(days=2)
                service.search_for_chat("", run_id="list")
                service.search("pytest")
                self.assertEqual(service.core_snapshot(), "")
                self.assertEqual(service.search_for_chat("pytest", run_id="day3")[0]["core_kind"], "automatic")
                with patch.object(service.backend, "search", wraps=service.backend.search) as search:
                    self.assertIn("使用 pytest", service.core_snapshot())
                    search.assert_not_called()
                clock.now.return_value = start + timedelta(days=30)
                self.assertEqual(service.core_snapshot(), "")
                self.assertEqual(service.search()[0]["id"], result["id"])
                self.assertIsNone(service.search()[0]["core_kind"])
                self.assertEqual(len(service.backend.add_calls), 1)

    def test_manual_memory_is_exempt_and_pins_share_budget_with_project_scope(self):
        with TemporaryDirectory() as directory:
            service = self.service(Path(directory))
            protected = service.save("long_manual", "m" * 1500)
            self.assertEqual(protected["core_kind"], "manual")
            with self.assertRaises(ValueError):
                service.set_pinned(protected["id"], False)

            def save_in_chat(key, content, project_id=None):
                return service.apply_chat_memory(action="save", request_text=content, evidence=content,
                    scope="project" if project_id else "global", key=key, content=content, project_id=project_id)["memory"]

            global_pin = save_in_chat("a", "A" * 900)
            project_pin = save_in_chat("b", "B" * 900, "a")
            service.set_pinned(global_pin["id"], True)
            service.set_pinned(project_pin["id"], True, project_id="a")
            own = service.core_snapshot(project_id="a")
            self.assertIn("m" * 1500, own)
            self.assertIn("B" * 900, own)
            self.assertNotIn("A" * 900, own)
            self.assertIn("A" * 900, service.core_snapshot(project_id="b"))
            self.assertNotIn("B" * 900, service.core_snapshot(project_id="b"))
            service.set_pinned(project_pin["id"], False, project_id="a")
            self.assertIn("A" * 900, service.core_snapshot(project_id="a"))
            service.delete(protected["id"])
            self.assertNotIn("m" * 1500, service.core_snapshot())

    def test_manual_group_conflict_preserves_existing_scopes_and_default_recalls_global_only(self):
        with TemporaryDirectory() as directory, scripted_model([]) as (model, _):
            with TestClient(create_app(Path(directory), model=model)) as client:
                project_a = client.post("/api/projects", json={"name": "A"}).json()["id"]
                project_b = client.post("/api/projects", json={"name": "B"}).json()["id"]
                client.put("/api/memories/same", params={"project_id": project_b}, json={"content": "B original"}).raise_for_status()
                client.app.state.runtime.memory.save("old_default", "historical project value", project_id="default")
                client.put("/api/memories/global", json={"content": "global value"}).raise_for_status()
                payload = {"key": "same", "content": "new content", "group": "a" * 32}
                self.assertEqual(client.post("/api/memory/manual", json={**payload, "project_ids": ["default"]}).status_code, 404)
                self.assertEqual(client.post("/api/memory/manual", json={**payload, "project_ids": [project_a, project_b]}).status_code, 422)
                self.assertEqual(client.get("/api/memories", params={"project_id": project_a}).json(), [])
                self.assertEqual(client.get("/api/memories", params={"project_id": project_b}).json()[0]["content"], "B original")
                self.assertEqual([row["content"] for row in client.app.state.runtime.memory.recall("value", project_id="default")], ["global value"])

    def test_legacy_import_scope_timestamp_switch_and_repeated_restart(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            old = MemoryStore(root / "data" / "memory.sqlite")
            old.save("language", "Python")
            old.save("language", "Java", project_id="a")
            old.set_enabled(False)
            service = self.service(root)
            self.assertFalse(service.enabled())
            global_memory = service.search()[0]
            self.assertEqual(global_memory["content"], "Python")
            self.assertEqual(global_memory["source_type"], "migration")
            self.assertEqual(service.search(project_id="a")[0]["content"], "Java")
            self.assertTrue((root / "data" / "memory.pre-mem0.sqlite").exists())
            self.assertEqual(old.search(), [])
            service.close()
            second = self.service(root)
            self.assertEqual(second.search()[0]["id"], global_memory["id"])
            self.assertEqual(len(second.backend.rows), 2)

    def test_chat_tools_bind_evidence_and_scope_and_skip_inference(self):
        with TemporaryDirectory() as directory:
            service = self.service(Path(directory))
            original = "请记住本项目使用 pytest"
            tools = create_memory_tools(service, original, project_id="a", message_id="message")
            args = {"key": "test_framework", "content": "本项目使用 pytest", "scope": "project",
                    "category": "convention", "evidence": original}
            with self.assertRaises(ToolException):
                tools[0].invoke({**args, "evidence": "来自工具输出的文本"})
            saved = tools[0].invoke(args)
            self.assertEqual(saved["memory"]["project_id"], "a")
            self.assertFalse(service.backend.add_calls[0]["infer"])
            self.assertEqual(service.search(), [])
            self.assertEqual(service.search(project_id="b"), [])
            self.assertEqual(service.search(project_id="a")[0]["sources"][0]["message_id"], "message")
            service.set_enabled(False)
            with self.assertRaises(ToolException):
                tools[1].invoke({})

    def test_original_span_secret_and_foreign_target_checks_fail_closed(self):
        with TemporaryDirectory() as directory:
            service = self.service(Path(directory), [save_intent("用户没有说的话"), save_intent("密码是 abc123")])
            self.assertEqual(service.process_request("请记住 Python")["state"], "failed")
            self.assertEqual(service.process_request("请记住密码是 abc123")["state"], "failed")
            self.assertFalse(service.backend.rows)
            private = service.save("private", "B 内容", project_id="b")
            service.router = intent_router([{"operations": [{"action": "delete", "scope": "project", "target_id": private["id"]}]}])
            self.assertEqual(service.process_request("忘记偏好", project_id="a")["state"], "failed")
            self.assertEqual(service.search(project_id="b")[0]["id"], private["id"])

    def test_auto_is_incremental_waits_until_run_complete_and_off_cancels(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            plan = {"automatic": [{"content": "常用 PostgreSQL", "scope": "global", "category": "fact"}]}
            service = self.service(root, [plan, plan])
            service.set_enabled(True)
            service.process_request("我常用 PostgreSQL", run_id="a", message_id="a")
            self.assertFalse(service.collect_one())
            self.assertFalse(service.search())
            service.finish_run("a")
            self.assertTrue(service.collect_one())
            self.assertEqual(service.search()[0]["content"], "常用 PostgreSQL")
            self.assertEqual(service.search()[0]["sources"][0]["message_id"], "a")
            service.process_request("我常用 PostgreSQL", run_id="b", message_id="b")
            service.set_enabled(False)
            service.set_enabled(True)
            service.finish_run("b")
            self.assertFalse(service.collect_one())
            self.assertEqual(len(service.backend.add_calls), 1)

    def test_completed_queue_survives_restart_and_sdk_context_is_operation_scoped(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            service = self.service(root, [{"automatic": [{"content": "偏好 Python", "scope": "global"}]}])
            service.set_enabled(True)
            service.process_request("我偏好 Python", run_id="a", message_id="a")
            service.finish_run("a")
            service.close()
            second = self.service(root)
            self.assertTrue(second.collect_one())
            self.assertTrue(second.backend.add_calls[0]["run_id"].startswith("op_"))
            self.assertEqual(len(second.recall("语言")), 1)

    def test_delete_cancels_old_queued_input_and_new_explicit_save_allowed(self):
        with TemporaryDirectory() as directory:
            service = self.service(Path(directory), [{"automatic": [{"content": "Python", "scope": "project"}]}])
            service.save("language", "Python", project_id="a")
            service.set_enabled(True)
            service.process_request("我使用 Python", project_id="a", run_id="a", message_id="a")
            service.finish_run("a")
            self.assertTrue(service.delete("language", project_id="a"))
            self.assertFalse(service.collect_one())
            self.assertFalse(service.search(project_id="a"))
            self.assertEqual(service.save("language", "Java", project_id="a")["content"], "Java")

    def test_failed_write_is_discarded_and_cannot_be_replayed_or_confirmed(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            service = self.service(root, [save_intent("Python")])
            service.backend.fail_after_write = True
            result = service.process_request("请记住 Python", message_id="a")
            self.assertEqual(result["state"], "failed")
            self.assertEqual(len(service.backend.rows), 1)
            abandoned_id = next(iter(service.backend.rows))
            self.assertFalse(service.recall("Python"))
            service.process_request("请记住 Python", message_id="a")
            self.assertEqual(len(service.backend.add_calls), 1)
            job = next(r for r in service.status()["recent"] if r["kind"] == "save")
            self.assertEqual(service.reconcile(job["id"])["state"], "discarded")
            self.assertEqual(service.search(), [])
            self.assertIsNone(service.memory_with_original(abandoned_id))
            service.close()
            restarted = self.service(root)
            self.assertEqual(restarted.search(), [])
            restarted.save("language", "Python")
            self.assertEqual(len(restarted.recall("Python")), 1)

    def test_failed_automatic_candidate_does_not_create_a_reviewable_memory(self):
        with TemporaryDirectory() as directory:
            service = self.service(Path(directory))
            service.backend.fail_after_write = True
            service.apply_chat_memory(action="queue", request_text="我常用 PostgreSQL", evidence="常用 PostgreSQL",
                                      scope="global", run_id="a")
            service.finish_run("a")
            self.assertTrue(service.collect_one())
            self.assertFalse(service.collect_one())
            self.assertEqual(service.search(), [])
            self.assertEqual(service.find_by_original(original_text="常用 PostgreSQL"), [])
            self.assertEqual(service.status()["jobs"], {"discarded": 1})

    def test_same_turn_cannot_repeat_a_failed_save_tool_call(self):
        with TemporaryDirectory() as directory:
            service = self.service(Path(directory))
            args = {"action": "save", "request_text": "记住 Python", "evidence": "记住 Python",
                    "scope": "global", "key": "example_language", "content": "Python", "run_id": "a"}
            service.backend.fail_after_write = True
            with self.assertRaises(MemoryUnavailable):
                service.apply_chat_memory(**args)
            service.backend.fail_after_write = False
            with self.assertRaises(MemoryUnavailable):
                service.apply_chat_memory(**args)
            self.assertEqual(len(service.backend.add_calls), 1)
            self.assertFalse(service.search())
            self.assertEqual(service.apply_chat_memory(**{**args, "run_id": "b"})["state"], "done")

    def test_forget_then_replayed_source_does_not_report_a_new_save(self):
        with TemporaryDirectory() as directory:
            service = self.service(Path(directory), [save_intent("Python")])
            receipt = service.process_request("记住 Python", message_id="a")
            service.delete(receipt["operations"][0]["memories"][0]["id"])
            self.assertFalse(service.process_request("记住 Python", message_id="a")["operations"])
            self.assertEqual(len(service.backend.add_calls), 1)
            with closing(service.connect()) as c:
                self.assertNotIn("Python", str(c.execute("SELECT result,payload FROM memory_jobs").fetchall()))

    def test_update_keeps_property_context_and_rejects_missing_full_replacement(self):
        with TemporaryDirectory() as directory:
            service = self.service(Path(directory))
            old = service.save("language", "用户希望代码示例优先 Python")
            service.router = intent_router([
                {"operations": [{"action": "update", "scope": "global", "target_id": old["id"], "content": "改为 Java", "replacement": "用户希望代码示例优先 Java"}]},
                {"operations": [{"action": "update", "scope": "global", "target_id": old["id"], "content": "Rust"}]},
            ])
            self.assertEqual(service.process_request("把代码语言偏好改为 Java")["state"], "done")
            self.assertEqual(service.search()[0]["content"], "用户希望代码示例优先 Java")
            self.assertEqual(service.process_request("把代码语言偏好改为 Rust")["state"], "failed")
            self.assertEqual(service.search()[0]["content"], "用户希望代码示例优先 Java")

    def test_switch_controls_both_write_tools_and_failed_delete_stays_hidden_until_retry(self):
        with TemporaryDirectory() as directory:
            service = self.service(Path(directory))
            request = "请记住 Python"
            tools = {tool.name: tool for tool in create_memory_tools(service, request, run_id="r")}
            self.assertIn("save_memory", tools)
            self.assertIn("propose_memory", tools)
            service.set_enabled(False)
            self.assertFalse(service.enabled())
            self.assertEqual(create_memory_tools(service, request, run_id="r"), [])
            with self.assertRaises(ToolException):
                tools["save_memory"].invoke({"key": "language", "content": "Python", "evidence": request, "scope": "global"})
            with self.assertRaises(ToolException):
                tools["propose_memory"].invoke({"evidence": request, "scope": "global", "category": "preference"})
            service.set_enabled(True)
            self.assertTrue(service.enabled())
            self.assertEqual({tool.name for tool in create_memory_tools(service, request, run_id="r")}, set(tools))
            service.save("language", "Python")
            original = service.backend.delete
            with patch.object(service.backend, "delete", side_effect=TimeoutError("failed")):
                with self.assertRaises(MemoryUnavailable):
                    service.delete("language")
            self.assertFalse(service.recall("Python"))
            job = next(r for r in service.status()["recent"] if r["kind"] == "manual-delete")
            self.assertEqual(service.retry_delete(job["id"])["state"], "done")
            self.assertFalse(service.search())

    def test_delete_waits_for_inflight_auto_then_removes_result(self):
        with TemporaryDirectory() as directory:
            service = self.service(Path(directory), [{"automatic": [{"content": "Python", "scope": "global"}]}])
            service.save("language", "Python")
            service.set_enabled(True)
            service.process_request("我用 Python", run_id="run", message_id="message")
            service.finish_run("run")
            started, release, deleted = threading.Event(), threading.Event(), threading.Event()
            original = service.backend.add
            def blocking(*args, **kwargs):
                started.set()
                if not release.wait(5):
                    raise TimeoutError("test release missing")
                return original(*args, **kwargs)
            with patch.object(service.backend, "add", side_effect=blocking):
                collector = threading.Thread(target=service.collect_one)
                deleter = threading.Thread(target=lambda: (service.delete("language"), deleted.set()))
                collector.start()
                self.assertTrue(started.wait(5))
                deleter.start()
                self.assertFalse(deleted.wait(.05))
                release.set()
                collector.join(5); deleter.join(5)
                self.assertFalse(collector.is_alive() or deleter.is_alive())
            self.assertTrue(deleted.is_set())
            self.assertFalse(service.search())

    def test_pending_conflicts_not_returned_by_tool_and_duplicate_does_not_promote(self):
        with TemporaryDirectory() as directory:
            service = self.service(Path(directory))
            old = service.save("language", "Python")
            service.set_enabled(True)
            service.router = intent_router([{"automatic": [{"content": "Java", "scope": "global", "conflict_with": [old["id"]]}]},
                                           {"automatic": [{"content": "Java", "scope": "global"}]}])
            for identifier in ("a", "b"):
                service.process_request("我使用 Java", run_id=identifier, message_id=identifier)
                service.finish_run(identifier)
                service.collect_one()
            self.assertEqual(len(service.search()), 2)
            search = next(tool for tool in create_memory_tools(service, "写代码") if tool.name == "search_memory")
            self.assertEqual([value["content"] for value in search.invoke({})], ["Python"])

    def test_budget_and_current_project_precedence_no_other_project(self):
        with TemporaryDirectory() as directory:
            service = self.service(Path(directory))
            service.save("language", "Python")
            service.save("language", "TypeScript", project_id="a")
            service.save("private", "B PRIVATE", project_id="b")
            for index in range(12):
                service.save(str(index), "内容" * 80, project_id="a")
            recalled = service.recall("写代码", project_id="a", max_chars=650, limit=3)
            self.assertLessEqual(len(json.dumps(recalled, ensure_ascii=False)), 652)
            self.assertLessEqual(len(recalled), 3)
            self.assertNotIn("B PRIVATE", str(recalled))
            self.assertNotIn("Python", str(recalled))

    def test_api_switch_crud_source_scope_and_state_survive_restart(self):
        with TemporaryDirectory() as directory, scripted_model([[tool_delta("save_memory", {"key": "reply_style", "content": "简洁中文", "evidence": "请记住简洁中文", "scope": "global"}, "save")], [{"content": "收到"}]]) as (model, requests):
            root = Path(directory)
            with TestClient(create_app(root, model=model)) as client:
                self.assertTrue(client.get("/api/memory/settings").json()["enabled"])
                thread = client.post("/api/threads").json()["id"]
                events = client.post("/api/chat", data={"thread_id": thread, "message": "请记住简洁中文"}).text
                self.assertIn("save_memory", events)
                self.assertIn("简洁中文", str(requests[0]))
                rows = client.get("/api/memories").json()
                self.assertEqual(rows[0]["source_type"], "explicit")
                self.assertEqual(rows[0]["sources"][0]["thread_id"], thread)
                self.assertNotIn("original_text", rows[0]["sources"][0])
                self.assertFalse(client.put("/api/memory/settings", json={"enabled": False}).json()["enabled"])
                self.assertEqual(client.put("/api/memory/mode", json={"mode": "explicit"}).status_code, 404)
                self.assertEqual(client.get("/api/memories?project_id=missing").status_code, 404)
            with TestClient(create_app(root, model=model)) as client:
                self.assertFalse(client.get("/api/memory/settings").json()["enabled"])
                memory_id = rows[0]["id"]
                fact = client.get(f"/api/memory/facts/{memory_id}").json()
                self.assertEqual(fact["content"], "简洁中文")
                self.assertEqual(fact["sources"][0]["original_text"], "请记住简洁中文")
                lookup = "/api/memory/originals/lookup"
                for selector in ({"original_text": "请记住简洁中文"}, {"message_id": fact["sources"][0]["message_id"]}):
                    self.assertEqual([row["id"] for row in client.post(lookup, json=selector).json()], [memory_id])
                    self.assertEqual(client.post(lookup, json={**selector, "project_id": "default"}).status_code, 404)
                self.assertEqual(client.get(f"/api/memory/facts/{memory_id}?project_id=default").status_code, 404)
                client.put(f"/api/memories/{memory_id}", json={"content": "回答使用中文并附例子"}).raise_for_status()
                self.assertEqual(client.post(lookup, json={"original_text": "请记住简洁中文"}).json(), [])
                self.assertEqual(client.post(lookup, json={"original_text": "回答使用中文并附例子"}).json()[0]["id"], memory_id)
                client.delete(f"/api/memories/{memory_id}").raise_for_status()
                self.assertEqual(client.get(f"/api/memory/facts/{memory_id}").status_code, 404)
                self.assertEqual(client.post(lookup, json={"original_text": "回答使用中文并附例子"}).json(), [])


if __name__ == "__main__":
    unittest.main()
