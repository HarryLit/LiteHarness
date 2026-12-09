import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from langchain_core.tools import ToolException

from apps.api.main import create_app
from liteharness.config import load_bocha_api_key
from liteharness.tools.web_search import create_web_search_tool
from test_agent import scripted_model, tool_delta


class WebSearchTests(unittest.TestCase):
    def test_key_precedence_and_empty_fallback(self):
        with TemporaryDirectory() as directory, patch.dict("os.environ", {"BOCHA_API_KEY": " "}):
            env_file = Path(directory) / ".env"
            self.assertEqual(load_bocha_api_key(env_file), "")
            env_file.write_text("BOCHA_API_KEY=file-key\n", encoding="utf-8")
            self.assertEqual(load_bocha_api_key(env_file), "file-key")
            with patch.dict("os.environ", {"BOCHA_API_KEY": " env-key "}):
                self.assertEqual(load_bocha_api_key(env_file), "env-key")

    def test_missing_key_skips_request(self):
        with patch("liteharness.tools.web_search.httpx.post") as post:
            with self.assertRaisesRegex(ToolException, "BOCHA_API_KEY"):
                create_web_search_tool("").invoke({"query": "Python"})
            post.assert_not_called()

    def test_model_can_disable_summary_and_receive_short_snippet(self):
        response = httpx.Response(200, json={"code": 200, "data": {"webPages": {"value": [
            {"url": "https://www.python.org/downloads/", "snippet": "获取安装包"},
        ]}}})
        tool = create_web_search_tool("test-key")
        with patch("liteharness.tools.web_search.httpx.post", return_value=response) as post:
            result = tool.invoke({"query": "Python 下载", "summary": False})
        self.assertIs(post.call_args.kwargs["json"]["summary"], False)
        self.assertEqual(result["results"][0]["snippet"], "获取安装包")

    def test_empty_and_invalid_results_and_sanitized_errors(self):
        tool = create_web_search_tool("private-test-key")
        cases = [
            (httpx.Response(400), "请检查搜索参数"),
            (httpx.Response(401, text="private-test-key"), "HTTP 401"),
            (httpx.Response(403, json={"code": "403"}), "余额不足"),
            (httpx.Response(200, json={"code": "403"}), "API 403.*余额不足"),
            (httpx.Response(200, json={"code": 429, "msg": "private-test-key"}), "API 429"),
            (httpx.Response(200, json={"data": {"webPages": {"value": {}}}}), "无法解析"),
            (httpx.Response(200, text="invalid JSON"), "无法解析"),
            (httpx.ReadTimeout("private-test-key"), "超时"),
        ]
        for outcome, expected in cases:
            with self.subTest(expected=expected), patch(
                "liteharness.tools.web_search.httpx.post", side_effect=[outcome]
            ):
                with self.assertRaisesRegex(ToolException, expected) as error:
                    tool.invoke({"query": "Python"})
                self.assertNotIn("private-test-key", str(error.exception))
        with patch("liteharness.tools.web_search.httpx.post", return_value=httpx.Response(200, json={"code": 200, "data": {}})):
            self.assertEqual(tool.invoke({"query": "Python"}), {"query": "Python", "results": []})

    def test_web_chat_calls_bocha_and_passes_sources_to_model(self):
        url = "https://docs.python.org/3/using/index.html"
        api_key = "test-credential-only-for-bocha"

        def respond(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.method, "POST")
            self.assertEqual(str(request.url), "https://api.bocha.cn/v1/web-search")
            self.assertEqual(request.headers["Authorization"], f"Bearer {api_key}")
            self.assertEqual(request.headers["Content-Type"], "application/json")
            self.assertEqual(json.loads(request.content), {
                "query": "Python 官方安装文档", "count": 2, "summary": True, "freshness": "oneYear",
            })
            return httpx.Response(200, json={"code": 200, "data": {"webPages": {"value": [
                {"url": "javascript:alert(1)"},
                {"name": "Python Setup and Usage", "url": url, "summary": "安装与配置指南", "siteName": "Python"},
                {"name": "Python 下载", "url": "https://www.python.org/downloads/", "snippet": "获取安装包"},
                {"url": "https://www.python.org/"},
            ]}}})

        turns = [
            [tool_delta("web_search", {"query": " Python 官方安装文档 ", "count": 2, "freshness": "oneYear"}, "web")],
            [{"content": f"参考 [Python 官方文档]({url})。"}],
        ]
        with (
            TemporaryDirectory() as directory,
            patch.dict("os.environ", {"BOCHA_API_KEY": ""}),
            httpx.Client(transport=httpx.MockTransport(respond)) as bocha,
            patch("liteharness.tools.web_search.httpx.post", side_effect=bocha.post),
            scripted_model(turns) as (model, requests),
        ):
            root = Path(directory)
            (root / ".env").write_text(f"BOCHA_API_KEY={api_key}\n", encoding="utf-8")
            with TestClient(create_app(root, model=model)) as client:
                identifier = client.post("/api/threads").json()["id"]
                response = client.post("/api/chat", data={"thread_id": identifier, "message": "联网查找 Python 官方安装文档"})
                self.assertEqual(response.status_code, 200)
                stream = [json.loads(line) for line in response.text.splitlines()]
                tool_result = next(event["message"] for event in stream if event["type"] == "tool_end")
                self.assertEqual(tool_result["status"], "success")
                sources = json.loads(tool_result["content"])["results"]
                self.assertEqual([source["snippet"] for source in sources], ["安装与配置指南", "获取安装包"])
                self.assertEqual(sources[0]["url"], url)
                definition = next(item["function"] for item in requests[0]["tools"] if item["function"]["name"] == "web_search")
                summary = definition["parameters"]["properties"]["summary"]
                self.assertEqual(summary["type"], "boolean")
                self.assertIs(summary["default"], True)
                self.assertIn("不确定时用 true", summary["description"])
                self.assertEqual(json.loads(requests[-1]["messages"][-1]["content"])["results"], sources)
                self.assertEqual(stream[-1]["type"], "done")
                self.assertNotIn(api_key, json.dumps(requests) + response.text)
