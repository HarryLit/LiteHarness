import base64
import io
import json
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import ToolException, tool
from PIL import Image

from apps.api.main import create_app
from liteharness.context import externalize_tools, summarize_messages, usage_report
from liteharness.memory import MemoryStore, create_memory_tools
from test_agent import scripted_model, tool_delta


def chat(client, identifier, text):
    response = client.post("/api/chat", data={"thread_id": identifier, "message": text})
    assert response.status_code == 200, response.text
    events = [json.loads(line) for line in response.text.splitlines()]
    assert events[-1]["type"] == "done", events
    return events


class ContextMemoryTests(unittest.TestCase):
    def test_explicit_memory_gating_update_delete_and_user_isolation(self):
        with TemporaryDirectory() as directory:
            store = MemoryStore(Path(directory) / "memory.sqlite")
            for request in ["写一个 Python 示例", "不要记住我的偏好"]:
                tools = {t.name: t for t in create_memory_tools(store, request)}
                with self.assertRaises(ToolException):
                    tools["save_memory"].invoke({"key": "code_language", "content": "Python", "evidence": "请记住：代码优先用 Python", "scope": "global"})
                with self.assertRaises(ToolException):
                    tools["delete_memory"].invoke({"key": "code_language", "evidence": request, "scope": "global"})
            # The legacy store cannot be written through chat tools.
            with self.assertRaises(ToolException):
                create_memory_tools(store, "请记住：代码优先用 Python")[0].invoke({"key": "code_language", "content": "Python", "evidence": "请记住：代码优先用 Python", "scope": "global"})
            store.save("code_language", "Python")
            store.save("code_language", "Java")
            self.assertEqual(store.search("code")[0]["content"], "Java")
            store.save("code_language", "Rust", user_id="someone-else")
            self.assertEqual(len(store.search()), 1)
            store.delete("code_language")
            self.assertEqual(store.search(), [])
            self.assertEqual(store.search(user_id="someone-else")[0]["content"], "Rust")

    def test_preferences_cross_threads_update_delete_and_restart(self):
        turns = [
            [tool_delta("save_memory", {"key": "code_language", "content": "Python", "evidence": "请记住：代码示例优先 Python", "scope": "global"}, "save")],
            [{"content": "已记住"}],
            [tool_delta("search_memory", {"query": "代码语言"}, "search-before")], [{"content": "Python 示例"}],
            [tool_delta("save_memory", {"key": "code_language", "content": "Java", "evidence": "请记住：代码示例改成 Java", "scope": "global"}, "update")],
            [{"content": "已更新"}],
            [tool_delta("delete_memory", {"key": "code_language", "scope": "global", "evidence": "忘记代码语言偏好"}, "forget")],
            [{"content": "已忘记"}],
            [tool_delta("search_memory", {"query": "代码语言"}, "search-after")], [{"content": "请指定语言"}],
        ]
        with TemporaryDirectory() as directory, scripted_model(turns) as (model, requests):
            root = Path(directory)
            with TestClient(create_app(root, model=model)) as client:
                a = client.post("/api/threads").json()["id"]
                chat(client, a, "请记住：代码示例优先 Python")
            with TestClient(create_app(root, model=model)) as client:
                b = client.post("/api/threads").json()["id"]
                chat(client, b, "写一个示例")
                result = next(m["content"] for m in requests[-1]["messages"] if m["role"] == "tool")
                self.assertEqual([row["content"] for row in json.loads(result)], ["Python"])
                chat(client, b, "请记住：代码示例改成 Java")
                memories = client.get("/api/memories").json()
                self.assertEqual([x["content"] for x in memories], ["Java"])
                chat(client, b, "忘记代码语言偏好")
                c = client.post("/api/threads").json()["id"]
                chat(client, c, "写一个示例")
                result = next(m["content"] for m in requests[-1]["messages"] if m["role"] == "tool")
                self.assertEqual(result, [])
                self.assertEqual(client.get("/api/memories").json(), [])

    def test_usage_counts_tools_images_and_provider_usage(self):
        messages = [SystemMessage(content="系统"), HumanMessage(content=[{"type": "text", "text": "图片"},
            {"type": "image_url", "image_url": {"url": "/api/attachments/example.png"}}]),
            AIMessage(content="答案", usage_metadata={"input_tokens": 99, "output_tokens": 3, "total_tokens": 102})]
        @tool
        def example(value: str) -> str:
            """Example tool."""
            return value
        result = usage_report(messages, [example], context_window=1024)
        self.assertEqual(result["image_count"], 1)
        self.assertGreater(result["tool_tokens_estimate"], 0)
        self.assertTrue(result["over_window_estimate"])
        self.assertEqual(result["last_usage"]["input_tokens"], 99)
        self.assertEqual(result["total_tokens_estimate"], result["input_tokens_estimate"] + 4096)

    def test_large_tool_preserves_complete_result_and_call_pair(self):
        with TemporaryDirectory() as directory:
            raw = "详细结果\n" * 10000
            message = ToolMessage(id="original", content=raw, name="read_file", tool_call_id="call")
            short = externalize_tools([message], Path(directory))[0]
            pointer = json.loads(short.content)
            self.assertEqual(Path(pointer["path"]).read_text(encoding="utf-8"), raw)
            self.assertEqual(short.id, message.id)
            self.assertEqual(short.tool_call_id, "call")
            self.assertLess(len(short.content), 5000)

    def test_long_tools_are_archived_before_context_externalization(self):
        raw = "original full text\n" * 3000
        with TemporaryDirectory() as directory, scripted_model([
            [tool_delta("large_result", {}, "large")], [{"content": "已读取"}],
        ]) as (model, requests):
            @tool
            def large_result() -> str:
                """Return long content."""
                return raw
            with TestClient(create_app(Path(directory), model=model)) as client:
                runtime = client.app.state.runtime
                runtime.tools.append(large_result)
                identifier = client.post("/api/threads").json()["id"]
                chat(client, identifier, "读取完整资料")
                content = json.loads(requests[1]["messages"][-1]["content"])
                self.assertEqual(Path(content["path"]).read_text(encoding="utf-8"), raw)
                history = client.get(f"/api/threads/{identifier}/messages").json()["messages"]
                self.assertEqual(next(m["content"] for m in history if m["role"] == "tool"), raw)

    def test_summary_preview_apply_preserves_history_pairing_and_continuation(self):
        turns = [
            [tool_delta("add_numbers", {"a": 1, "b": 2}, "sum")], [{"content": "结果3，目标文件 result.md"}],
            [{"content": "接下来保存 result.md"}],
            [{"content": "用户目标：保存 result.md；已算出3；尚未写入文件。"}],
            [{"content": "继续保存"}],
        ]
        with TemporaryDirectory() as directory, scripted_model(turns) as (model, requests):
            root = Path(directory)
            with TestClient(create_app(root, model=model)) as client:
                identifier = client.post("/api/threads").json()["id"]
                chat(client, identifier, "算1加2然后保存 result.md")
                chat(client, identifier, "先告诉我下一步")
                runtime = client.app.state.runtime
                config = runtime.config(identifier)
                before = runtime.history_graph.get_state(config).values["messages"]
                archive = runtime.history(identifier)
                choice = client.get("/api/models").json()["default"]
                preview = client.post(f"/api/threads/{identifier}/summary/preview", json=choice)
                self.assertEqual(preview.status_code, 200, preview.text)
                usage = client.get(f"/api/threads/{identifier}/usage").json()
                self.assertEqual(usage["request_count"], 4)
                ledger_rows = client.get(f"/api/threads/{identifier}/model-requests").json()["items"]
                self.assertEqual(sum(row["purpose"] == "summary" for row in ledger_rows), 1)
                self.assertEqual(before, runtime.history_graph.get_state(config).values["messages"])
                applied = client.post(f"/api/threads/{identifier}/summary/apply", json={"token": preview.json()["token"]})
                self.assertEqual(applied.status_code, 200, applied.text)
                compressed = runtime.history_graph.get_state(config).values["messages"]
                self.assertLess(len(compressed), len(before))
                record = applied.json()["record"]
                self.assertEqual(record["role"], "compact")
                self.assertEqual(record["content"], preview.json()["summary"])
                self.assertEqual(runtime.history(identifier), [*archive, record])
                self.assertIn("result.md", compressed[1].text)
                self.assertFalse(any(isinstance(m, ToolMessage) for m in compressed))
                chat(client, identifier, "继续")
                system_notes = [m["content"] for m in requests[-1]["messages"] if m["role"] == "system"]
                self.assertEqual(len(system_notes), 1)
                self.assertIn(preview.json()["summary"], system_notes[0])
                self.assertEqual(client.post(f"/api/threads/{identifier}/summary/apply", json={"token": preview.json()["token"]}).status_code, 409)
            with TestClient(create_app(root, model=model)) as client:
                history = client.get(f"/api/threads/{identifier}/messages").json()["messages"]
                self.assertEqual(len(history), len(archive) + 3)
                self.assertEqual([item for item in history if item["role"] == "compact"], [record])
                self.assertTrue(any(m["role"] == "tool" for m in history))

    def test_direct_compact_blocks_other_requests_until_the_summary_is_applied(self):
        with TemporaryDirectory() as directory, scripted_model([
            [{"content": "第一轮回答"}], [{"content": "第二轮回答"}], [{"content": "压缩摘要"}],
        ]) as (model, _):
            with TestClient(create_app(Path(directory), model=model)) as client:
                thread_id = client.post("/api/threads").json()["id"]
                chat(client, thread_id, "第一轮")
                chat(client, thread_id, "第二轮")
                runtime = client.app.state.runtime
                original_history = runtime.history(thread_id)
                model_choice = client.get("/api/models").json()["default"]
                endpoint = f"/api/threads/{thread_id}/summary/compact"
                ready, proceed = Event(), Event()
                commit = runtime.commit_summary

                def pause_before_apply(*args):
                    ready.set()
                    if not proceed.wait(10):
                        raise RuntimeError("测试没有释放摘要应用步骤。")
                    return commit(*args)

                with patch.object(runtime, "commit_summary", side_effect=pause_before_apply), ThreadPoolExecutor(1) as pool:
                    pending = pool.submit(client.post, endpoint, json=model_choice)
                    try:
                        self.assertTrue(ready.wait(10))
                        self.assertEqual(client.post(endpoint, json=model_choice).status_code, 409)
                        self.assertEqual(client.post("/api/chat", data={"thread_id": thread_id, "message": "抢先发送"}).status_code, 409)
                        self.assertEqual(runtime.history(thread_id), original_history)
                    finally:
                        proceed.set()
                    response = pending.result(10)
                self.assertEqual(response.status_code, 200, response.text)
                record = response.json()["record"]
                self.assertEqual(record["role"], "compact")
                self.assertTrue(record["content"].endswith("\n压缩摘要"))
                self.assertEqual(runtime.history(thread_id), [*original_history, record])
                self.assertNotIn(thread_id, runtime.maintenance)

    def test_summary_after_restart_with_pending_tool_does_not_require_an_extra_turn(self):
        with TemporaryDirectory() as directory, scripted_model([
            [{"content": "旧问题的回答"}],
            [{"content": ""}],
            [{"content": "已回答旧问题。"}],
            [{"content": "可以继续。"}],
        ]) as (model, requests):
            root = Path(directory)
            with TestClient(create_app(root, model=model)) as client:
                identifier = client.post("/api/threads").json()["id"]
                chat(client, identifier, "旧问题")
                runtime = client.app.state.runtime
                runtime.store.reserve(identifier, "interrupted-run", "中断的任务", "interrupted-input")
                runtime.history_graph.update_state(runtime.config(identifier), {"messages": [
                    HumanMessage(id="interrupted-input", content="执行工具"),
                    AIMessage(content="", tool_calls=[
                        {"name": "add_numbers", "args": {"a": 1, "b": 2}, "id": "pending"},
                    ]),
                ]}, as_node="model")

            with TestClient(create_app(root, model=model)) as client:
                runtime = client.app.state.runtime
                config = runtime.config(identifier)
                before = runtime.history_graph.get_state(config)
                archive = runtime.history(identifier)
                self.assertEqual(runtime.store.get(identifier)["status"], "interrupted")
                self.assertEqual(before.next, ("tools",))
                choice = client.get("/api/models").json()["default"]
                endpoint = f"/api/threads/{identifier}/summary/preview"
                failed = client.post(endpoint, json=choice)
                self.assertEqual(failed.status_code, 409, failed.text)
                self.assertIn("有效正文", failed.json()["detail"])
                self.assertEqual(runtime.history_graph.get_state(config).config, before.config)
                preview = client.post(endpoint, json=choice)
                self.assertEqual(preview.status_code, 200, preview.text)
                self.assertEqual(runtime.history_graph.get_state(config).config, before.config)
                self.assertEqual(runtime.history(identifier), archive)

                applied = client.post(f"/api/threads/{identifier}/summary/apply", json={"token": preview.json()["token"]})
                self.assertEqual(applied.status_code, 200, applied.text)
                snapshot = runtime.history_graph.get_state(config)
                self.assertFalse(snapshot.next)
                tool_results = [m for m in snapshot.values["messages"] if isinstance(m, ToolMessage)]
                self.assertEqual([(m.tool_call_id, m.status) for m in tool_results], [("pending", "error")])
                self.assertEqual([item for item in runtime.history(identifier) if item["role"] != "compact"][-1]["status"], "interrupted")
                chat(client, identifier, "继续")
                self.assertEqual(len(requests), 4)
                result = next(m for m in requests[-1]["messages"] if m["role"] == "tool")
                self.assertEqual(result["tool_call_id"], "pending")
                self.assertIn("未确认", result["content"])

    def test_history_pagination_does_not_read_execution_graph_and_prunes(self):
        turns = [[{"content": f"答复{index}"}] for index in range(4)]
        with TemporaryDirectory() as directory, scripted_model(turns) as (model, _):
            with TestClient(create_app(Path(directory), model=model)) as client:
                runtime = client.app.state.runtime
                identifier = client.post("/api/threads").json()["id"]
                for index in range(4):
                    chat(client, identifier, f"请求{index}")
                with runtime.checkpointer.cursor(transaction=False) as cursor:
                    self.assertLessEqual(cursor.execute("SELECT COUNT(*) FROM checkpoints WHERE thread_id=?", (identifier,)).fetchone()[0], 3)
                from unittest.mock import patch
                with patch.object(runtime.history_graph, "get_state", side_effect=AssertionError("历史不应读取图状态")):
                    newest = client.get(f"/api/threads/{identifier}/messages?limit=3").json()
                    older = client.get(f"/api/threads/{identifier}/messages?limit=3&before={newest['next_before']}").json()
                    oldest = client.get(f"/api/threads/{identifier}/messages?limit=3&before={older['next_before']}").json()
                    combined = oldest["messages"] + older["messages"] + newest["messages"]
                    self.assertEqual(len(combined), 8)
                    self.assertEqual(len({m["id"] for m in combined}), 8)
                    self.assertIsNone(oldest["next_before"])
                    index = client.get(f"/api/threads/{identifier}/message-index").json()["items"]
                    self.assertEqual([item["preview"] for item in index], [f"请求{i}" for i in range(4)])
                    window = client.get(f"/api/threads/{identifier}/message-window", params={"around": index[1]["id"], "limit": 3})
                    self.assertEqual(window.status_code, 200)
                    self.assertEqual(len(window.json()["messages"]), 3)
                    self.assertIn(index[1]["id"], [message["id"] for message in window.json()["messages"]])
                    self.assertEqual(client.get(f"/api/threads/{identifier}/message-window", params={"around": "missing"}).status_code, 404)
                    self.assertEqual(client.get(f"/api/threads/{identifier}/message-window").status_code, 422)
                    self.assertEqual(len(client.get(f"/api/threads/{identifier}/export").json()["messages"]), 8)

    def test_old_base64_checkpoint_migration_and_reclamation(self):
        image = io.BytesIO()
        Image.new("RGB", (2, 2), "red").save(image, format="PNG")
        data = image.getvalue()
        url = "data:image/png;base64," + base64.b64encode(data).decode()
        with TemporaryDirectory() as directory, scripted_model([]) as (model, _):
            root = Path(directory)
            with TestClient(create_app(root, model=model)) as client:
                runtime = client.app.state.runtime
                identifier = client.post("/api/threads").json()["id"]
                runtime.history_graph.update_state(runtime.config(identifier), {"messages": [HumanMessage(content=[{"type": "image_url", "image_url": {"url": url}}]), AIMessage(content="旧图片")]}, as_node="model")
            with TestClient(create_app(root, model=model)) as client:
                runtime = client.app.state.runtime
                history = client.get(f"/api/threads/{identifier}/messages").json()["messages"]
                reference = history[0]["images"][0]
                self.assertTrue(reference.startswith("/api/attachments/"))
                self.assertEqual(client.get(reference).content, data)
                latest = runtime.history_graph.get_state(runtime.config(identifier)).values["messages"]
                self.assertNotIn("data:image", str(latest))
                with runtime.checkpointer.cursor(transaction=False) as cursor:
                    self.assertEqual(cursor.execute("SELECT COUNT(*) FROM checkpoints WHERE thread_id=?", (identifier,)).fetchone()[0], 1)

    def test_summary_failure_and_chunking_leave_original_unchanged(self):
        messages = [HumanMessage(content="旧任务" * 200), AIMessage(content="旧结果"), HumanMessage(content="新任务"), AIMessage(content="最新结果")]
        seen = []
        def invoke(values):
            seen.append(values[-1].text)
            return AIMessage(content="摘要含 path/file.py")
        summary, tail = summarize_messages(messages, invoke, chunk_chars=200)
        self.assertGreater(len(seen), 1)
        self.assertEqual(tail, messages[-2:])
        self.assertIn("path/file.py", summary.text)
        with self.assertRaisesRegex(ValueError, "有效正文"):
            summarize_messages(messages, lambda values: AIMessage(content=""))
        self.assertEqual(messages[0].text, "旧任务" * 200)

    def test_multiple_compactions_keep_independent_records(self):
        turns = [[{"content": "第一轮"}], [{"content": "第二轮"}], [{"content": "第一次摘要"}],
                 [{"content": "第三轮"}], [{"content": "第二次摘要"}]]
        with TemporaryDirectory() as directory, scripted_model(turns) as (model, _):
            root = Path(directory)
            with TestClient(create_app(root, model=model)) as client:
                identifier = client.post("/api/threads").json()["id"]
                chat(client, identifier, "一")
                chat(client, identifier, "二")
                choice = client.get("/api/models").json()["default"]
                records = []
                for index in range(2):
                    if index:
                        chat(client, identifier, "三")
                    preview = client.post(f"/api/threads/{identifier}/summary/preview", json=choice).json()
                    applied = client.post(f"/api/threads/{identifier}/summary/apply", json={"token": preview["token"]})
                    self.assertEqual(applied.status_code, 200, applied.text)
                    records.append(applied.json()["record"])
                self.assertNotEqual(records[0]["id"], records[1]["id"])
                self.assertIn("第一次摘要", records[0]["content"])
                self.assertIn("第二次摘要", records[1]["content"])
            with TestClient(create_app(root, model=model)) as client:
                history = client.get(f"/api/threads/{identifier}/messages").json()["messages"]
                self.assertEqual([item for item in history if item["role"] == "compact"], records)

    def test_summary_retains_complete_latest_tool_turn(self):
        latest = [HumanMessage(content="本轮计算"), AIMessage(content="", tool_calls=[
            {"name": "add_numbers", "args": {"a": 1, "b": 2}, "id": "latest", "type": "tool_call"}]),
            ToolMessage(content="3", tool_call_id="latest"), AIMessage(content="结果3")]
        _, tail = summarize_messages([HumanMessage(content="旧任务"), AIMessage(content="旧回答"), *latest],
                                     lambda values: AIMessage(content="旧任务已完成"))
        self.assertEqual(tail, latest)
        self.assertEqual(tail[1].tool_calls[0]["id"], tail[2].tool_call_id)

    def test_summary_busy_failure_and_stale_preview_preserve_context(self):
        with TemporaryDirectory() as directory, scripted_model([
            [{"content": "第一轮"}], [{"content": "第二轮"}], [{"content": ""}],
            [{"content": "早期任务已完成，保留相关路径。"}], [{"content": "新一轮"}],
        ]) as (model, _):
            with TestClient(create_app(Path(directory), model=model)) as client:
                runtime = client.app.state.runtime
                identifier = client.post("/api/threads").json()["id"]
                chat(client, identifier, "第一轮")
                chat(client, identifier, "第二轮")
                before = runtime.history_graph.get_state(runtime.config(identifier)).values["messages"]
                choice = client.get("/api/models").json()["default"]
                endpoint = f"/api/threads/{identifier}/summary/preview"
                for _ in range(runtime.model_calls.max_calls):
                    runtime.model_calls.slots.acquire()
                try:
                    self.assertEqual(client.post(endpoint, json=choice).status_code, 429)
                finally:
                    for _ in range(runtime.model_calls.max_calls):
                        runtime.model_calls.slots.release()
                self.assertFalse(runtime.maintenance)
                self.assertEqual(client.post(endpoint, json=choice).status_code, 409)
                self.assertEqual(before, runtime.history_graph.get_state(runtime.config(identifier)).values["messages"])
                preview = client.post(endpoint, json=choice).json()
                chat(client, identifier, "继续聊天让预览过期")
                self.assertEqual(client.post(f"/api/threads/{identifier}/summary/apply", json={"token": preview["token"]}).status_code, 409)
                self.assertEqual(len(client.get(f"/api/threads/{identifier}/messages").json()["messages"]), 6)

    def test_context_settings_are_model_scoped_and_validated(self):
        with TemporaryDirectory() as directory, scripted_model([]) as (model, _):
            with TestClient(create_app(Path(directory), model=model)) as client:
                catalog = client.get("/api/models").json()
                choice = catalog["default"]
                identifier = client.post("/api/threads").json()["id"]
                settings = {**choice, "context_window": 12288, "output_reserve": 4096}
                self.assertEqual(client.put("/api/context/settings", json=settings).status_code, 200)
                result = client.get(f"/api/threads/{identifier}/context", params={"provider": choice["provider"], "model": choice["model"]}).json()
                self.assertEqual(result["context_window"], 12288)
                self.assertEqual(result["output_reserve"], 4096)
                provider = catalog["providers"][0]
                other = client.get(f"/api/threads/{identifier}/context", params={"provider": provider["id"], "model": provider["models"][0]["id"]}).json()
                self.assertEqual(other["context_window"], other["max_context_window"])
                self.assertEqual(other["output_reserve"], other["max_output_tokens"])
                self.assertEqual(client.put("/api/context/settings", json={**settings, "context_window": 4095}).status_code, 422)
                self.assertEqual(client.get("/api/threads/missing/context").status_code, 404)


if __name__ == "__main__":
    unittest.main()
