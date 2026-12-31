import json
import socket
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from types import SimpleNamespace

import psutil
import uvicorn
from langchain_core.tools import ToolException
from mcp.server import MCPServer
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from liteharness.mcp_client import MCPRegistry, tool_name


FIXTURE = Path(__file__).parent / "fixtures" / "mcp_test_server.py"


def configuration(root):
    path = root / "mcp.json"
    path.write_text(json.dumps({"servers": {"sample": {"command": "${PYTHON}", "args": [str(FIXTURE.resolve())], "env": {"PID_FILE": str(root / "pid.json")}}}}), encoding="utf-8")
    return path


class MCPTests(unittest.TestCase):
    def test_streamable_http_discovers_and_calls_with_environment_header(self):
        server = MCPServer("http-test")

        @server.tool()
        def echo(value: str) -> str:
            return value

        application = server.streamable_http_app(json_response=True, stateless_http=True)

        async def authenticate(request, call_next):
            if request.headers.get("authorization") != "Bearer local-test-token":
                return Response(status_code=401)
            return await call_next(request)

        application.add_middleware(BaseHTTPMiddleware, dispatch=authenticate)
        with socket.socket() as listener, TemporaryDirectory() as directory:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            runner = uvicorn.Server(uvicorn.Config(application, log_level="error"))
            thread = threading.Thread(target=runner.run, kwargs={"sockets": [listener]}, daemon=True)
            thread.start()
            try:
                deadline = time.monotonic() + 10
                while not runner.started and thread.is_alive() and time.monotonic() < deadline:
                    time.sleep(.02)
                self.assertTrue(runner.started)
                path = Path(directory) / "mcp.json"
                path.write_text(json.dumps({"servers": {"remote": {
                    "transport": "http", "url": f"http://127.0.0.1:{port}/mcp",
                    "headers": {"Authorization": "Bearer ${MCP_TEST_HEADER}"},
                }}}), encoding="utf-8")
                with patch.dict("os.environ", {"MCP_TEST_HEADER": "local-test-token"}):
                    registry = MCPRegistry(path)
                    self.assertEqual(registry.catalog()[0]["status"], "ready")
                    self.assertEqual(registry.tools()[0].invoke({"value": "over HTTP"}), "over HTTP")
            finally:
                runner.should_exit = True
                thread.join(timeout=10)

    def test_real_discovery_schema_call_and_error_redaction(self):
        with TemporaryDirectory() as directory:
            registry = MCPRegistry(configuration(Path(directory)))
            self.assertEqual(registry.catalog()[0]["status"], "ready")
            tools = {tool.name: tool for tool in registry.tools()}
            echo = tools[tool_name("sample", "echo")]
            self.assertEqual(echo.invoke({"value": "hello"}), "hello")
            with self.assertRaisesRegex(ToolException, "JSON Schema"):
                echo.invoke({"value": 4})
            with self.assertRaises(ToolException) as caught:
                tools[tool_name("sample", "fail")].invoke({})
            self.assertNotIn("test-secret-value", str(caught.exception))

    def test_timeout_and_cancel_clean_real_processes(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            registry = MCPRegistry(configuration(root))
            registry.configs["sample"].timeout_seconds = 3
            tools = {tool.name: tool for tool in registry.tools()}
            with self.assertRaisesRegex(ToolException, "超时"):
                tools[tool_name("sample", "wait")].invoke({})
            self.assertTrue((root / "pid.json").exists(), "必须实际进入工具")
            self.assert_processes_gone(root)
            stopped = threading.Event()
            def stop_after_started():
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    if (root / "pid.json").exists():
                        stopped.set()
                        return
                    time.sleep(.03)
            (root / "pid.json").unlink()
            registry.configs["sample"].timeout_seconds = 15
            watcher = threading.Thread(target=stop_after_started)
            watcher.start()
            try:
                tool = next(tool for tool in registry.tools(stopped.is_set) if tool.name == tool_name("sample", "wait"))
                with self.assertRaisesRegex(ToolException, "停止"):
                    tool.invoke({})
            finally:
                stopped.set()
                watcher.join(timeout=16)
            self.assert_processes_gone(root)

    def assert_processes_gone(self, root):
        identifiers = json.loads((root / "pid.json").read_text())
        for pid in identifiers:
            self.assertFalse(psutil.pid_exists(pid), f"MCP 进程 {pid} 未清理")

    def test_unavailable_disabled_bad_configuration_and_names(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "mcp.json"
            self.assertEqual(MCPRegistry(path).catalog(), [])
            for data in ["{", json.dumps({"servers": []})]:
                path.write_text(data)
                self.assertEqual(MCPRegistry(path).catalog()[0]["status"], "error")
            path.write_text(json.dumps({"servers": {"off": {"enabled": False}, "bad": {"command": "not-existing-executable"}, "missing": {"command": "${PYTHON}", "env_from": ["MCP_TEST_MISSING_KEY"]}}}))
            registry = MCPRegistry(path)
            self.assertEqual({item["id"]: item["status"] for item in registry.catalog()}, {"off": "disabled", "bad": "error", "missing": "error"})
            self.assertEqual(registry.tools(), [])
            self.assertNotEqual(tool_name("a", "a-b"), tool_name("a", "a.b"))
            self.assertLessEqual(len(tool_name("a" * 24, "x" * 1000)), 64)

    def test_discovery_repeated_cursor_and_limits(self):
        class Client:
            async def list_tools(self, **kwargs):
                return SimpleNamespace(tools=[], next_cursor="repeated")
        with TemporaryDirectory() as directory:
            registry = MCPRegistry(Path(directory) / "absent")
            import anyio
            with self.assertRaisesRegex(ValueError, "游标重复"):
                anyio.run(registry._discover, Client())

    def test_server_gone_call_fails_without_automatic_retry(self):
        with TemporaryDirectory() as directory:
            registry = MCPRegistry(configuration(Path(directory)))
            registry.configs["sample"].command = "not-existing-executable"
            tool = next(tool for tool in registry.tools() if tool.name == tool_name("sample", "echo"))
            with self.assertRaises(ToolException):
                tool.invoke({"value": "hello"})
