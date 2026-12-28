import base64
import io
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.language_models import BaseChatModel
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool
from PIL import Image

from apps.api.main import create_app
from test_agent import scripted_model, tool_delta


def events(response):
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.text.splitlines() if line.strip()]


class APITests(unittest.TestCase):
    def test_revising_history_starts_a_branch_with_only_the_earlier_turns(self):
        for compacted in (False, True):
            with self.subTest(compacted=compacted), TemporaryDirectory() as directory, scripted_model([
                [{"content": reply}] for reply in ("第一轮回复", "原始回复", "后续回复", "新回复")
            ]) as (model, requests), TestClient(create_app(Path(directory), model=model)) as client:
                identifier = client.post("/api/threads").json()["id"]
                questions = ("第一轮提问", "待修改的提问", "之后的提问")
                image = io.BytesIO()
                Image.new("RGB", (2, 2), "red").save(image, format="PNG")
                for question in questions:
                    attachment = {"image": ("red.png", image.getvalue(), "image/png")} if question == questions[1] else None
                    events(client.post("/api/chat", data={"thread_id": identifier, "message": question}, files=attachment))
                runtime = client.app.state.runtime
                if compacted:
                    snapshot = runtime.history_graph.get_state(runtime.config(identifier))
                    runtime.commit_summary(identifier, snapshot, {
                        "token": "test", "summary": SystemMessage(id="context-summary", content="提到了待修改的提问"),
                        "tail": snapshot.values["messages"][-2:],
                    })
                source = client.get(f"/api/threads/{identifier}/messages").json()["messages"]
                target = next(item for item in source if item["content"] == questions[1])
                response = client.post("/api/chat", data={
                    "thread_id": identifier, "revise_message_id": target["id"], "message": "改过的提问",
                })
                self.assertEqual(response.status_code, 200, response.text)
                branch = response.json()["thread_id"]
                self.assertNotEqual(branch, identifier)
                deadline = time.monotonic() + 5
                while runtime.store.get(branch)["active_run_id"] and time.monotonic() < deadline:
                    time.sleep(0.01)
                result = client.get(f"/api/threads/{branch}/messages").json()["messages"]
                self.assertEqual([item["content"] for item in result], [questions[0], "第一轮回复", "改过的提问", "新回复"])
                self.assertTrue(target["images"])
                self.assertEqual(result[2]["images"], target["images"])
                sent = json.dumps(requests[-1]["messages"], ensure_ascii=False)
                self.assertIn(questions[0], sent)
                self.assertIn("data:image/png;base64,", sent)
                self.assertNotIn(questions[1], sent)
                self.assertNotIn(questions[2], sent)
                self.assertEqual(client.get(f"/api/threads/{identifier}/messages").json()["messages"], source)

    def test_current_location_uses_this_requests_client_address(self):
        cases = (
            ("127.0.0.1", "https://get.geojs.io/v1/ip/geo.json", "network_egress_ip"),
            ("1.1.1.1", "https://get.geojs.io/v1/ip/geo/1.1.1.1.json", "client_ip"),
            ("192.168.1.50", None, None),
        )
        for peer, url, source in cases:
            with self.subTest(peer=peer), TemporaryDirectory() as directory, scripted_model([
                [tool_delta("get_approximate_location_by_ip", {}, "location")], [{"content": "定位结束"}],
            ]) as (model, requests), patch("liteharness.tools.location.httpx.get") as lookup:
                lookup.return_value = httpx.Response(200, json={"city": "Example City", "country": "Example", "ip": "1.1.1.1"})
                with TestClient(create_app(Path(directory), model=model), base_url="http://localhost", client=(peer, 50000)) as client:
                    identifier = client.post("/api/threads").json()["id"]
                    headers = {"x-forwarded-for": "8.8.8.8"} if not url else {}
                    result = events(client.post("/api/chat", data={"thread_id": identifier, "message": "我现在在哪？"}, headers=headers))
                self.assertEqual(result[-1]["type"], "done")
                self.assertIn("get_approximate_location_by_ip", [tool["function"]["name"] for tool in requests[0]["tools"]])
                message = next(event["message"] for event in result if event["type"] == "tool_end")
                if url:
                    lookup.assert_called_once_with(url, timeout=5.0, follow_redirects=False)
                    self.assertEqual(message["status"], "success")
                    self.assertEqual(json.loads(message["content"]), {
                        "provider": "GeoJS", "source": source, "precision": "approximate", "country": "Example", "city": "Example City",
                    })
                else:
                    lookup.assert_not_called()
                    self.assertEqual(message["status"], "error")
                    self.assertIn("请提供所在城市", message["content"])

    def test_rejects_more_than_ten_images_before_processing(self):
        with TemporaryDirectory() as directory, scripted_model([]) as (model, _):
            with TestClient(create_app(Path(directory), model=model)) as client:
                identifier = client.post("/api/threads").json()["id"]
                files = [("images", (f"{i}.png", b"image", "image/png")) for i in range(11)]
                response = client.post("/api/chat", data={"thread_id": identifier}, files=files)
                self.assertEqual(response.status_code, 422)
                self.assertIn("最多添加 10 张", response.json()["detail"])

    def test_timing_includes_preparation_and_full_tool_cycle(self):
        @tool
        def timed_tool() -> str:
            """Wait briefly to verify tool execution is included in timing."""
            time.sleep(1.1)
            return "完成"

        with TemporaryDirectory() as directory, scripted_model([
            [tool_delta("timed_tool", {}, "timed")], [{"content": "完成"}],
        ]) as (model, _), patch("apps.api.runtime.get_tools", return_value=[timed_tool]):
            with TestClient(create_app(Path(directory), model=model)) as client:
                identifier = client.post("/api/threads").json()["id"]
                runtime = client.app.state.runtime
                original = runtime.registry.model_definition
                def slow_validation(choice):
                    time.sleep(0.2)
                    return original(choice)
                with patch.object(runtime.registry, "model_definition", side_effect=slow_validation):
                    result = events(client.post("/api/chat", data={"thread_id": identifier, "message": "执行工具"}))
                run = result[-1]["run"]
                self.assertGreaterEqual(run["elapsed_ms"], 1300)
                self.assertEqual(run["status"], "complete")
                self.assertEqual(client.get(f"/api/threads/{identifier}/messages").json()["messages"][0]["run"]["elapsed_ms"], run["elapsed_ms"])

    def test_interrupted_run_does_not_count_server_downtime(self):
        with TemporaryDirectory() as directory, scripted_model([]) as (model, _):
            root = Path(directory)
            with TestClient(create_app(root, model=model)) as client:
                runtime = client.app.state.runtime
                identifier = client.post("/api/threads").json()["id"]
                self.assertTrue(runtime.store.reserve(identifier, "unfinished", "未完成", "message"))
            with TestClient(create_app(root, model=model)) as client:
                run = client.app.state.runtime.store.run("unfinished")
                self.assertEqual(run["status"], "interrupted")
                self.assertIsNone(run["finished_at"])
                self.assertIsNone(run["elapsed_ms"])

    def test_delete_thread_cleans_history_and_rejects_active_run(self):
        with TemporaryDirectory() as directory, scripted_model([[{"content": "完成"}]]) as (model, _):
            root = Path(directory)
            with TestClient(create_app(root, model=model)) as client:
                identifier = client.post("/api/threads").json()["id"]
                other = client.post("/api/threads").json()["id"]
                events(client.post("/api/chat", data={"thread_id": identifier, "message": "你好"}))
                runtime = client.app.state.runtime
                self.assertTrue(runtime.store.reserve(other, "active", "忙碌"))
                self.assertEqual(client.delete(f"/api/threads/{other}").status_code, 409)
                self.assertEqual(client.delete(f"/api/threads/{identifier}").status_code, 200)
                self.assertEqual(client.get(f"/api/threads/{identifier}/messages").status_code, 404)
                self.assertEqual(runtime.archive.all(identifier), [])
                self.assertEqual(runtime.store.runs_for_thread(identifier), {})
                with runtime.checkpointer.cursor(transaction=False) as cursor:
                    self.assertEqual(cursor.execute("SELECT count(*) FROM checkpoints WHERE thread_id=?", (identifier,)).fetchone()[0], 0)
                runtime.store.finish(other, "active", "complete")
            with TestClient(create_app(root, model=model)) as client:
                self.assertEqual([thread["id"] for thread in client.get("/api/threads").json()], [other])

    def test_run_timings_are_persisted_per_turn_after_restart(self):
        with TemporaryDirectory() as directory, scripted_model([[{"content": "一"}], [{"content": "二"}]]) as (model, _):
            root = Path(directory)
            with TestClient(create_app(root, model=model)) as client:
                identifier = client.post("/api/threads").json()["id"]
                for text in ("第一轮", "第二轮"):
                    result = events(client.post("/api/chat", data={"thread_id": identifier, "message": text}))
                    self.assertEqual(result[0]["run"]["status"], "running")
                    self.assertEqual(result[-1]["run"]["status"], "complete")
                    self.assertIsNotNone(result[-1]["run"]["finished_at"])
            with TestClient(create_app(root, model=model)) as client:
                messages = client.get(f"/api/threads/{identifier}/messages").json()["messages"]
                runs = [message["run"] for message in messages if message["role"] == "user"]
                self.assertEqual(len(runs), 2)
                self.assertNotEqual(runs[0]["id"], runs[1]["id"])
                self.assertTrue(all(run["started_at"] <= run["finished_at"] for run in runs))

    def test_multiple_images_and_legacy_field_survive_restart(self):
        pictures = []
        for color in ["red", "blue", "green"]:
            image = io.BytesIO()
            Image.new("RGB", (2, 2), color).save(image, format="PNG")
            pictures.append(image.getvalue())
        with TemporaryDirectory() as directory, scripted_model([[{"content": "已收到三张"}], [{"content": "继续比较"}]]) as (model, requests):
            root = Path(directory)
            with TestClient(create_app(root, model=model)) as client:
                identifier = client.post("/api/threads").json()["id"]
                result = events(client.post("/api/chat", data={"thread_id": identifier, "message": "比较图片"}, files=[
                    ("image", ("legacy.png", pictures[0], "image/png")),
                    ("images", ("blue.png", pictures[1], "image/png")),
                    ("images", ("green.png", pictures[2], "image/png")),
                ]))
                self.assertEqual(result[-1]["type"], "done")
                blocks = requests[0]["messages"][-1]["content"]
                self.assertEqual(blocks[0], {"type": "text", "text": "比较图片"})
                self.assertEqual([blocks[i]["text"] for i in (1, 3, 5)], ["Image 1:", "Image 2:", "Image 3:"])
                self.assertEqual([base64.b64decode(blocks[i]["image_url"]["url"].split(",", 1)[1]) for i in (2, 4, 6)], pictures)
            with TestClient(create_app(root, model=model)) as client:
                history = client.get(f"/api/threads/{identifier}/messages").json()["messages"]
                self.assertEqual(history[0]["content"], "比较图片")
                self.assertEqual([client.get(url).content for url in history[0]["images"]], pictures)
                result = events(client.post("/api/chat", data={"thread_id": identifier, "message": "继续"}))
                self.assertEqual(result[-1]["type"], "done")
                restored = requests[-1]["messages"][1]["content"]
                self.assertEqual([restored[i]["text"] for i in (1, 3, 5)], ["Image 1:", "Image 2:", "Image 3:"])
                self.assertEqual([base64.b64decode(restored[i]["image_url"]["url"].split(",", 1)[1]) for i in (2, 4, 6)], pictures)

    def test_model_capacity_error_is_terminal_and_next_request_can_run(self):
        with TemporaryDirectory() as directory, scripted_model([[{"content": "恢复成功"}]]) as (model, requests):
            with TestClient(create_app(Path(directory), model=model)) as client:
                runtime = client.app.state.runtime
                identifier = client.post("/api/threads").json()["id"]
                for _ in range(runtime.model_calls.max_calls):
                    runtime.model_calls.slots.acquire()
                try:
                    result = events(client.post("/api/chat", data={"thread_id": identifier, "message": "忙时请求"}))
                    self.assertEqual(result[-1]["type"], "error")
                    self.assertTrue(any("并发已达上限" in str(event.get("message", "")) for event in result))
                    self.assertIsNone(runtime.store.get(identifier)["active_run_id"])
                    self.assertFalse(requests)
                finally:
                    for _ in range(runtime.model_calls.max_calls):
                        runtime.model_calls.slots.release()
                result = events(client.post("/api/chat", data={"thread_id": identifier, "message": "继续"}))
                self.assertEqual(result[-1]["type"], "done")

    def test_concurrent_threads_keep_checkpoints_isolated(self):
        barrier = threading.Barrier(4)

        class ConcurrentModel(BaseChatModel):
            @property
            def _llm_type(self):
                return "concurrency-test"

            def bind_tools(self, tools, **kwargs):
                return self

            def _generate(self, messages, **kwargs):
                barrier.wait(timeout=8)
                return ChatResult(generations=[ChatGeneration(message=AIMessage(content=messages[-1].text))])

        with TemporaryDirectory() as directory, TestClient(create_app(Path(directory), model=ConcurrentModel())) as client:
            identifiers = [client.post("/api/threads").json()["id"] for _ in range(4)]

            def chat_many(identifier):
                for index in range(3):
                    result = events(client.post("/api/chat", data={"thread_id": identifier, "message": f"{identifier}-{index}"}))
                    self.assertEqual(result[-1]["type"], "done")

            with ThreadPoolExecutor(max_workers=4) as pool:
                jobs = [pool.submit(chat_many, identifier) for identifier in identifiers]
                for identifier in identifiers:
                    self.assertEqual(client.get(f"/api/threads/{identifier}/messages").status_code, 200)
                for job in jobs:
                    job.result(timeout=20)
            for identifier in identifiers:
                history = client.get(f"/api/threads/{identifier}/messages").json()["messages"]
                self.assertEqual(len(history), 6)
                self.assertTrue(all(identifier in message["content"] for message in history))
            with client.app.state.runtime.checkpointer.cursor(transaction=False) as cursor:
                self.assertEqual(cursor.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_cancel_without_tokens_discards_late_model_result(self):
        entered, release = threading.Event(), threading.Event()

        class BlockingModel(BaseChatModel):
            @property
            def _llm_type(self):
                return "blocked-test"

            def bind_tools(self, tools, **kwargs):
                return self

            def _generate(self, messages, **kwargs):
                entered.set()
                if not release.wait(timeout=8):
                    raise RuntimeError("测试未释放请求")
                return ChatResult(generations=[ChatGeneration(message=AIMessage(content="迟到的回答"))])

        with TemporaryDirectory() as directory, TestClient(create_app(Path(directory), model=BlockingModel(disable_streaming=True))) as client:
            runtime = client.app.state.runtime
            identifier = runtime.store.create()["id"]
            run = runtime.start(identifier, HumanMessage(content="等待回答"))
            try:
                self.assertTrue(entered.wait(timeout=5))
                self.assertTrue(runtime.cancel(run.id))
                run.worker.join(timeout=1)
                self.assertFalse(run.worker.is_alive(), "停止不能依赖模型返回或新 token")
                self.assertEqual(runtime.store.get(identifier)["status"], "cancelled")
                before = runtime.history(identifier)
                self.assertFalse(any(message["content"] == "迟到的回答" for message in before))
            finally:
                release.set()
                runtime.model_calls.close()
            self.assertEqual(runtime.history(identifier), before)

    def test_thread_rename_is_persisted_and_validated(self):
        with TemporaryDirectory() as directory, scripted_model([]) as (model, requests):
            root = Path(directory)
            with TestClient(create_app(root, model=model)) as client:
                identifier = client.post("/api/threads").json()["id"]
                result = client.patch(f"/api/threads/{identifier}", json={"title": "  项目排查  "})
                self.assertEqual(result.status_code, 200)
                self.assertEqual(result.json()["title"], "项目排查")
                self.assertEqual(client.patch(f"/api/threads/{identifier}", json={"title": " "}).status_code, 422)
                self.assertEqual(client.patch(f"/api/threads/{identifier}", json={"title": "x" * 81}).status_code, 422)
                self.assertEqual(client.patch("/api/threads/missing", json={"title": "名称"}).status_code, 404)
            with TestClient(create_app(root, model=model)) as client:
                self.assertEqual(client.get("/api/threads").json()[0]["title"], "项目排查")

    def test_streaming_tools_history_and_restart(self):
        with TemporaryDirectory() as directory, scripted_model([
            [{"reasoning_content": "计算一下"}, tool_delta("add_numbers", {"a": 1, "b": 2}, "sum")],
            [{"content": "结果为3"}], [{"content": "之前的结果是3"}],
        ], streaming=None) as (model, requests):
            root = Path(directory)
            with TestClient(create_app(root, model=model)) as client:
                thread = client.post("/api/threads").json()
                result = events(client.post("/api/chat", data={"thread_id": thread["id"], "message": "计算1加2"}))
                self.assertEqual(result[0]["type"], "start")
                self.assertEqual(result[-1]["type"], "done")
                self.assertIn("tool_start", [event["type"] for event in result])
                self.assertIn("tool_end", [event["type"] for event in result])
                self.assertTrue(any(event.get("thinking") == "计算一下" for event in result))
                history = client.get(f"/api/threads/{thread['id']}/messages").json()
                self.assertEqual(history["messages"][-1]["content"], "结果为3")
                self.assertEqual(history["thread"]["status"], "complete")
                self.assertEqual(history["messages"][0]["role"], "user")
            with TestClient(create_app(root, model=model)) as client:
                self.assertEqual(len(client.get("/api/threads").json()), 1)
                events(client.post("/api/chat", data={"thread_id": thread["id"], "message": "之前的结果是什么"}))
                self.assertTrue(any(message["role"] == "tool" for message in requests[-1]["messages"]))
                self.assertEqual(len([message for message in requests[-1]["messages"] if message["role"] == "system"]), 1)

    def test_new_thread_has_independent_context(self):
        with TemporaryDirectory() as directory, scripted_model([[{"content": "A"}], [{"content": "B"}]]) as (model, requests):
            with TestClient(create_app(Path(directory), model=model)) as client:
                for text in ["第一段对话", "第二段对话"]:
                    thread = client.post("/api/threads").json()
                    events(client.post("/api/chat", data={"thread_id": thread["id"], "message": text}))
            self.assertEqual([message["role"] for message in requests[-1]["messages"]], ["system", "user"])

    def test_image_is_passed_to_model_and_restored(self):
        image = io.BytesIO()
        Image.new("RGB", (2, 2), "red").save(image, format="PNG")
        with TemporaryDirectory() as directory, scripted_model([[{"content": "红色图片"}], [{"content": "仍是红色图片"}]]) as (model, requests):
            with TestClient(create_app(Path(directory), model=model)) as client:
                identifier = client.post("/api/threads").json()["id"]
                result = events(client.post("/api/chat", data={"thread_id": identifier, "message": "看一下"}, files={"image": ("red.png", image.getvalue(), "image/png")}))
                self.assertEqual(result[-1]["type"], "done")
                content = requests[0]["messages"][-1]["content"]
                self.assertEqual(content[1], {"type": "text", "text": "Image 1:"})
                url = content[2]["image_url"]["url"]
                self.assertEqual(base64.b64decode(url.split(",", 1)[1]), image.getvalue())
                history = client.get(f"/api/threads/{identifier}/messages").json()
                reference = history["messages"][0]["images"][0]
                self.assertTrue(reference.startswith("/api/attachments/"))
                self.assertEqual(client.get(reference).content, image.getvalue())
                saved = client.app.state.runtime.history_graph.get_state(client.app.state.runtime.config(identifier)).values["messages"]
                self.assertNotIn("base64,", str(saved))
                self.assertEqual(client.get("/api/attachments/invalid").status_code, 404)
                rejected = client.post("/api/chat", data={"thread_id": identifier, "message": "换文字模型", "model_provider": "deepseek", "model_name": "deepseek-v4-pro", "model_thinking": "auto"})
                self.assertEqual(rejected.status_code, 422)
                self.assertIn("不支持图片", rejected.json()["detail"])
            with TestClient(create_app(Path(directory), model=model)) as client:
                self.assertEqual(client.get(reference).content, image.getvalue())
                result = events(client.post("/api/chat", data={"thread_id": identifier, "message": "继续看图"}))
                self.assertEqual(result[-1]["type"], "done")
                self.assertEqual(requests[-1]["messages"][1]["content"][2]["image_url"]["url"], url)

    def test_invalid_inputs_and_unknown_thread(self):
        with TemporaryDirectory() as directory, scripted_model([]) as (model, requests):
            with TestClient(create_app(Path(directory), model=model)) as client:
                identifier = client.post("/api/threads").json()["id"]
                self.assertEqual(client.post("/api/chat", data={"thread_id": identifier}).status_code, 422)
                self.assertEqual(client.post("/api/chat", data={"thread_id": "missing", "message": "hello"}).status_code, 404)
                self.assertEqual(client.get("/api/threads/missing/messages").status_code, 404)
                self.assertEqual(client.post("/api/chat", data={"thread_id": identifier}, files={"image": ("bad.png", b"bad", "image/png")}).status_code, 422)
                bad_checksum = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl6VxkAAAAASUVORK5CYII=")
                self.assertEqual(client.post("/api/chat", data={"thread_id": identifier}, files={"image": ("bad.png", bad_checksum, "image/png")}).status_code, 422)
                self.assertFalse(requests)

    def test_model_error_can_be_followed_by_new_request(self):
        with TemporaryDirectory() as directory, scripted_model([
            httpx.Response(400, json={"error": {"message": "unsupported", "type": "invalid_request_error"}}),
            [{"content": "恢复成功"}],
        ]) as (model, requests):
            with TestClient(create_app(Path(directory), model=model)) as client:
                identifier = client.post("/api/threads").json()["id"]
                result = events(client.post("/api/chat", data={"thread_id": identifier, "message": "失败请求"}))
                self.assertEqual(result[-1]["type"], "error")
                result = events(client.post("/api/chat", data={"thread_id": identifier, "message": "继续"}))
                self.assertEqual(result[-1]["type"], "done")

    def test_cancel_and_concurrent_request_conflict(self):
        entered, release = threading.Event(), threading.Event()

        @tool
        def slow_tool() -> str:
            """等待测试信号后返回。"""
            entered.set()
            if not release.wait(timeout=8):
                raise RuntimeError("测试未释放工具")
            return "工具已完成"

        with TemporaryDirectory() as directory, scripted_model([
            [tool_delta("slow_tool", {}, "slow")], [{"content": "继续成功"}],
        ]) as (model, requests), patch("apps.api.runtime.get_tools", return_value=[slow_tool]):
            with TestClient(create_app(Path(directory), model=model)) as client:
                identifier = client.post("/api/threads").json()["id"]
                responses = []
                worker = threading.Thread(target=lambda: responses.append(client.post("/api/chat", data={"thread_id": identifier, "message": "运行工具"})))
                worker.start()
                try:
                    self.assertTrue(entered.wait(timeout=5))
                    self.assertEqual(client.post("/api/chat", data={"thread_id": identifier, "message": "冲突任务"}).status_code, 409)
                    run_id = client.get("/api/threads").json()[0]["active_run_id"]
                    self.assertEqual(client.post(f"/api/runs/{run_id}/cancel").json()["status"], "stopping")
                finally:
                    release.set()
                    worker.join(timeout=8)
                self.assertFalse(worker.is_alive())
                self.assertEqual(events(responses[0])[-1]["type"], "cancelled")
                history = client.get(f"/api/threads/{identifier}/messages").json()
                self.assertEqual(history["thread"]["status"], "cancelled")
                self.assertTrue(any(message["role"] == "tool" and "工具已完成" in message["content"] for message in history["messages"]))
                self.assertEqual(events(client.post("/api/chat", data={"thread_id": identifier, "message": "继续"}))[-1]["type"], "done")
                self.assertEqual(len(requests), 2)

    def test_interrupted_checkpoint_is_repaired_after_restart(self):
        with TemporaryDirectory() as directory, scripted_model([[{"content": "可以继续"}]]) as (model, requests):
            root = Path(directory)
            with TestClient(create_app(root, model=model)) as client:
                runtime = client.app.state.runtime
                identifier = client.post("/api/threads").json()["id"]
                runtime.store.reserve(identifier, "previous-run", "旧任务")
                runtime.history_graph.update_state(runtime.config(identifier), {"messages": [
                    HumanMessage(content="旧任务"),
                    AIMessage(content="", tool_calls=[{"name": "add_numbers", "args": {"a": 1, "b": 2}, "id": "pending"}]),
                ]}, as_node="model")
            with TestClient(create_app(root, model=model)) as client:
                self.assertEqual(client.get("/api/threads").json()[0]["status"], "interrupted")
                result = events(client.post("/api/chat", data={"thread_id": identifier, "message": "继续"}))
                self.assertEqual(result[-1]["type"], "done")
                self.assertTrue(any(message.get("tool_call_id") == "pending" for message in requests[0]["messages"]))


if __name__ == "__main__":
    unittest.main()
