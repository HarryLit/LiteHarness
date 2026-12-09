import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from apps.api.main import create_app
from liteharness.config import ModelSettings
from liteharness.context import request_usage
from liteharness.model import CompatibleChatOpenAI, create_model_from_settings
from test_agent import tool_delta
from test_context_memory import chat


class RequestUsageTests(unittest.TestCase):
    def test_unknown_and_zero_cache_are_distinct(self):
        missing = request_usage(AIMessage(content="无统计"))
        self.assertIsNone(missing["cached_tokens"])
        self.assertIsNone(missing["cache_hit_rate"])
        for details in [{}, {"cache_read": 0}]:
            result = request_usage(AIMessage(content="正常", usage_metadata={
                "input_tokens": 100, "output_tokens": 5, "total_tokens": 105,
                "input_token_details": details,
            }))
            self.assertEqual(result["cached_tokens"], details.get("cache_read"))
            self.assertEqual(result["cache_hit_rate"], 0 if details else None)

    def test_responses_and_openai_compatible_details(self):
        for field in ["input_tokens_details", "prompt_tokens_details"]:
            message = AIMessage(content="响应", response_metadata={"usage": {
                "input_tokens": 100, "output_tokens": 10, field: {"cached_tokens": 60},
            }})
            result = request_usage(message)
            self.assertEqual(result["cached_tokens"], 60)
            self.assertEqual(result["uncached_tokens"], 40)
            self.assertEqual(result["cache_hit_rate"], .6)

    def test_stream_usage_requested_only_for_known_providers(self):
        for provider in ["openai", "deepseek", "dashscope"]:
            with httpx.Client() as client:
                model = create_model_from_settings(ModelSettings("mock", "test", provider=provider), http_client=client)
                self.assertTrue(model.stream_usage)

    def test_streamed_deepseek_tool_requests_survive_summary_and_restart(self):
        requests = []
        def respond(request):
            payload = json.loads(request.content)
            requests.append(payload)
            self.assertEqual(payload["stream_options"], {"include_usage": True})
            index = len(requests)
            delta = tool_delta("add_numbers", {"a": 1, "b": 2}, "usage-tool") if index == 1 else {"content": "结果3"}
            def event(choices, **extra):
                return "data: " + json.dumps({"id": f"usage-{index}", "object": "chat.completion.chunk",
                    "model": "mock", "created": 0, "choices": choices, **extra})
            events = [event([{"index": 0, "delta": delta, "finish_reason": None}]),
                      event([{"index": 0, "delta": {}, "finish_reason": "tool_calls" if index == 1 else "stop"}]),
                      event([], usage={"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110,
                                       "prompt_cache_hit_tokens": 64 if index == 1 else 0,
                                       "prompt_cache_miss_tokens": 36 if index == 1 else 100}), "data: [DONE]"]
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, text="\n\n".join(events))

        with TemporaryDirectory() as directory, httpx.Client(transport=httpx.MockTransport(respond)) as transport:
            model = CompatibleChatOpenAI(model="mock", api_key="test", streaming=True,
                                         stream_usage=True, http_client=transport)
            with TestClient(create_app(Path(directory), model=model)) as client:
                identifier = client.post("/api/threads").json()["id"]
                chat(client, identifier, "计算1加2")
                endpoint = f"/api/threads/{identifier}/context"
                stats = client.get(endpoint).json()["requests"]
                self.assertEqual(len(stats), 2)
                self.assertEqual([row["cached_tokens"] for row in stats], [0, 64])
                self.assertEqual(stats[1]["uncached_tokens"], 36)
                self.assertAlmostEqual(stats[1]["cache_hit_rate"], .64)
                self.assertEqual(stats[0]["model"], client.get("/api/models").json()["default"]["model"])
                # 模拟压缩后检查点不再含旧消息，归档统计仍完整且没有重复。
                runtime = client.app.state.runtime
                from langchain_core.messages import RemoveMessage, SystemMessage
                from langgraph.graph.message import REMOVE_ALL_MESSAGES
                runtime.history_graph.update_state(runtime.config(identifier), {"messages": [
                    RemoveMessage(id=REMOVE_ALL_MESSAGES), SystemMessage(content="压缩摘要"),
                ]}, as_node="model")
                self.assertEqual(client.get(endpoint).json()["requests"], stats)
            with TestClient(create_app(Path(directory), model=model)) as client:
                self.assertEqual(client.get(endpoint).json()["requests"], stats)


if __name__ == "__main__":
    unittest.main()
