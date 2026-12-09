import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from langchain_core.tools import ToolException

from apps.api.main import create_app
from liteharness.tools.webpage import read_webpage
from test_agent import scripted_model, tool_delta


class WebpageTests(unittest.TestCase):
    def client(self, handler):
        return httpx.Client(transport=httpx.MockTransport(handler))

    def test_extract_redirect_encoding_and_pagination(self):
        real_client = httpx.Client
        def respond(request):
            if request.url.path == "/old":
                return httpx.Response(302, headers={"location": "/install"})
            self.assertNotIn("authorization", request.headers)
            return httpx.Response(200, headers={"content-type": "text/html; charset=gb18030"},
                content='<title>安装说明</title><nav>导航</nav><main><h1>安装</h1><pre>pip install demo\n  # 注释</pre><script>bad()</script></main>'.encode("gb18030"))
        with patch("liteharness.tools.webpage.httpx.Client", side_effect=lambda **kw: real_client(transport=httpx.MockTransport(respond), **kw)):
            first = read_webpage.invoke({"url": "https://example.org/old", "max_chars": 5})
            rest = read_webpage.invoke({"url": first["url"], "start_char": first["next_start_char"]})
        self.assertEqual(first["title"], "安装说明")
        self.assertEqual(first["url"], "https://example.org/install")
        self.assertTrue(first["truncated"])
        self.assertIn("pip install demo\n  # 注释", first["content"] + rest["content"])
        self.assertNotIn("导航", first["content"] + rest["content"])
        self.assertNotIn("bad()", rest["content"])

    def test_errors_are_actionable(self):
        for url in ["file:///etc/passwd", "https://user:secret@example.org", "", "http://[broken"]:
            with self.subTest(url=url), self.assertRaises(ToolException):
                read_webpage.invoke({"url": url})
        real_client = httpx.Client
        cases = [
            (httpx.Response(403), "HTTP 403"),
            (httpx.Response(200, headers={"content-type": "application/pdf"}), "不是 HTML"),
            (httpx.Response(200, headers={"content-type": "text/html"}, text="<script>render()</script>"), "JavaScript"),
            (httpx.Response(302, headers={"location": "file:///bad"}), "HTTP/HTTPS"),
            (httpx.Response(302, headers={"location": "/loop"}), "重定向次数"),
            (httpx.Response(200, headers={"content-type": "text/html"}, content=b"x" * (2 * 1024 * 1024 + 1)), "2 MiB"),
            (httpx.ReadTimeout("secret"), "超时"),
        ]
        for outcome, expected in cases:
            def respond(request):
                if isinstance(outcome, Exception):
                    raise outcome
                return outcome
            with self.subTest(expected=expected), patch("liteharness.tools.webpage.httpx.Client", side_effect=lambda **kw: real_client(transport=httpx.MockTransport(respond), **kw)):
                with self.assertRaisesRegex(ToolException, expected):
                    read_webpage.invoke({"url": "https://example.org"})

    def test_search_read_save_web_flow(self):
        url = "https://www.python-httpx.org/"
        report = f"# HTTPX 安装\n\npip install httpx\n\n来源：{url}\n"
        turns = [
            [tool_delta("web_search", {"query": "HTTPX 官方安装"}, "search")],
            [tool_delta("read_webpage", {"url": url}, "read")],
            [tool_delta("write_file", {"path": "install.md", "content": report}, "save")],
            [{"content": "已阅读官方页面并保存 install.md。"}],
        ]
        real_client = httpx.Client
        def respond(request):
            return httpx.Response(200, headers={"content-type": "text/html"}, text="<title>HTTPX</title><main><h2>Installation</h2><pre>pip install httpx</pre></main>")
        with TemporaryDirectory() as directory, scripted_model(turns) as (model, requests), patch(
            "liteharness.tools.web_search.httpx.post", return_value=httpx.Response(200, json={"data": {"webPages": {"value": [{"name": "HTTPX", "url": url}]}}})
        ), patch("liteharness.tools.webpage.httpx.Client", side_effect=lambda **kw: real_client(transport=httpx.MockTransport(respond), **kw)):
            root = Path(directory)
            turns[2] = [tool_delta("write_file", {"folder": str((root / "workspace").resolve()), "path": "install.md", "content": report}, "save")]
            (root / ".env").write_text("BOCHA_API_KEY=test\n", encoding="utf-8")
            with TestClient(create_app(root, model=model)) as client:
                identifier = client.post("/api/threads").json()["id"]
                response = client.post("/api/chat", data={"thread_id": identifier, "message": "查找 HTTPX 官方安装方法，阅读后保存 Markdown"})
                events = [json.loads(line) for line in response.text.splitlines()]
                self.assertEqual(events[-1]["type"], "done")
                self.assertEqual([e["message"]["name"] for e in events if e["type"] == "tool_end"], ["web_search", "read_webpage", "write_file"])
                self.assertIn("pip install httpx", requests[2]["messages"][-1]["content"])
                self.assertEqual((root / "workspace/install.md").read_text(encoding="utf-8"), report)


if __name__ == "__main__":
    unittest.main()
