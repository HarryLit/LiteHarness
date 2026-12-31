"""Bounded MCP sessions adapted to synchronous LangChain tools."""

from contextlib import asynccontextmanager
import hashlib
import json
import os
import re
import threading
from contextvars import Context
from pathlib import Path
from collections.abc import Callable
from typing import Literal
from urllib.parse import urlsplit

import anyio
from jsonschema import Draft202012Validator
from langchain_core.tools import StructuredTool, ToolException
from mcp import Client, StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client
from pydantic import BaseModel, ConfigDict, Field
from liteharness.python_executable import child_python


class ServerConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool = True
    command: str = ""
    args: list[str] = Field(default_factory=list)
    cwd: str = "."
    timeout_seconds: int | float = Field(default=15, ge=1, le=120)
    env: dict[str, str] = Field(default_factory=dict)
    env_from: list[str] = Field(default_factory=list)
    transport: Literal["stdio", "http"] | None = None
    url: str | None = None
    headers: dict[str, str] | None = None

    def validate_connection(self):
        if self.transport == "http":
            try:
                url = urlsplit(self.url or "")
                if (url.scheme not in {"http", "https"} or not url.hostname or url.username is not None
                        or url.fragment or any(char.isspace() for char in self.url or "")):
                    raise ValueError()
                _ = url.port
            except ValueError:
                raise ValueError("请填写有效的 HTTP 或 HTTPS MCP URL，凭据请通过请求头配置。") from None
            if any(not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", key)
                   or "\n" in value or "\r" in value for key, value in (self.headers or {}).items()):
                raise ValueError("HTTP 请求头名称或值无效。")
        elif not self.command.strip() or len(self.args) > 100:
            raise ValueError("请填写启动命令，参数最多 100 项。")


def expand_environment(value: str) -> str:
    def replace(match):
        key = match[1]
        if key not in os.environ:
            raise ToolException("MCP 所需环境变量未设置。")
        return os.environ[key]
    return re.sub(r"\$\{(?:env:)?([A-Za-z_][A-Za-z0-9_]*)\}", replace, value)


def tool_name(server: str, name: str) -> str:
    digest = hashlib.sha256(name.encode()).hexdigest()[:10]
    prefix = f"mcp_{server}__"
    clean = re.sub(r"[^a-zA-Z0-9_-]", "_", name) or "tool"
    return f"{prefix}{clean[:64 - len(prefix) - len(digest) - 1]}_{digest}"


class MCPRegistry:
    def __init__(self, path: Path):
        self.path = path.resolve()
        self.configs: dict[str, ServerConfig] = {}
        self.definitions: dict[str, list] = {}
        self.statuses: dict[str, dict] = {}
        self.lock = threading.RLock()
        if not path.exists():
            return
        try:
            if path.stat().st_size > 65536:
                raise ValueError()
            data = json.loads(path.read_text(encoding="utf-8"))
            if set(data) != {"servers"} or not isinstance(data["servers"], dict) or len(data["servers"]) > 8:
                raise ValueError()
        except (OSError, UnicodeError, ValueError, TypeError):
            self.statuses["configuration"] = {"id": "configuration", "status": "error", "error": "MCP 配置无效。", "tools": []}
            return
        for name, raw in data["servers"].items():
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,23}", name):
                self.statuses["configuration"] = {"id": "configuration", "status": "error", "error": "MCP 服务 ID 无效。", "tools": []}
                continue
            self.statuses[name] = {"id": name, "status": "disabled", "tools": []}
            try:
                config = ServerConfig.model_validate(raw)
                if not config.enabled:
                    continue
                config.validate_connection()
                self.configs[name] = config
                definitions = self._run(name, self._discover)
                for definition in definitions:
                    if len(json.dumps(definition.input_schema)) > 32768 or len(definition.description or "") > 8000:
                        raise ValueError()
                    Draft202012Validator.check_schema(definition.input_schema)
                names = [tool_name(name, item.name) for item in definitions]
                if len(set(names)) != len(names):
                    raise ValueError()
                self.definitions[name] = definitions
                self.statuses[name] = {"id": name, "status": "ready", "tools": names}
            except Exception:
                self.statuses[name] = {"id": name, "status": "error", "error": "MCP 配置或工具发现失败，请检查本地配置及诊断日志。", "tools": []}

    async def _discover(self, client):
        definitions, cursor, seen = [], None, set()
        for _ in range(20):
            page = await client.list_tools(cursor=cursor)
            definitions.extend(page.tools)
            if len(definitions) > 100:
                raise ValueError("MCP 工具过多。")
            cursor = page.next_cursor
            if not cursor:
                return definitions
            if cursor in seen:
                raise ValueError("MCP 游标重复。")
            seen.add(cursor)
        raise ValueError("MCP 工具分页超出上限。")

    @asynccontextmanager
    async def _connect(self, config: ServerConfig):
        if config.transport == "http":
            headers = {key: expand_environment(value) for key, value in (config.headers or {}).items()}
            async with create_mcp_http_client(headers=headers) as http_client:
                async with Client(streamable_http_client(config.url, http_client=http_client)) as client:
                    yield client
            return

        expand = expand_environment if config.transport == "stdio" else lambda value: value
        environment = {key: expand(value) for key, value in config.env.items()}
        for key in config.env_from:
            if key not in os.environ:
                raise ToolException("MCP 所需环境变量未设置。")
            environment[key] = os.environ[key]
        parameters = StdioServerParameters(
            command=child_python() if config.command == "${PYTHON}" else expand(config.command),
            args=[expand(arg) for arg in config.args],
            cwd=(self.path.parent / expand(config.cwd)).resolve(), env=environment,
        )
        log = self.path.parent / "data" / "mcp.stderr.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as errlog:
            async with Client(stdio_client(parameters, errlog=errlog)) as client:
                yield client

    def _run(self, name: str, operation, should_stop: Callable[[], bool] = lambda: False):
        config = self.configs[name]
        if should_stop():
            raise ToolException("MCP 调用已停止。")

        async def invoke():
            stopped, result = False, None
            async def watch(scope):
                nonlocal stopped
                while True:
                    if should_stop():
                        stopped = True
                        scope.cancel()
                        return
                    await anyio.sleep(.05)
            with anyio.fail_after(config.timeout_seconds):
                async with anyio.create_task_group() as group:
                    group.start_soon(watch, group.cancel_scope)
                    async with self._connect(config) as client:
                        result = await operation(client)
                    group.cancel_scope.cancel()
            if stopped:
                raise ToolException("MCP 调用已停止。")
            return result
        try:
            # to_thread copies async-library context markers from the API loop.
            # This synchronous worker owns its own loop and must start clean.
            return Context().run(anyio.run, invoke)
        except ToolException:
            raise
        except TimeoutError:
            raise ToolException("MCP 操作超时，连接已关闭。") from None
        except Exception:
            # Commands, arguments and environment values must not leak through errors.
            raise ToolException("MCP 连接或调用失败，请检查服务与本地诊断日志。") from None

    def tools(self, should_stop: Callable[[], bool] = lambda: False) -> list[StructuredTool]:
        result = []
        for server, definitions in self.definitions.items():
            for definition in definitions:
                def make_call(server, definition):
                    def call(**arguments):
                        if not Draft202012Validator(definition.input_schema).is_valid(arguments):
                            raise ToolException("MCP 工具参数不符合 JSON Schema。")
                        async def invoke(client):
                            return await client.call_tool(definition.name, arguments)
                        value = self._run(server, invoke, should_stop)
                        if value.is_error:
                            raise ToolException("MCP 服务返回工具错误，请检查参数或服务诊断日志。")
                        text = [block.text for block in value.content if block.type == "text"]
                        unsupported = sorted({block.type for block in value.content if block.type != "text"})
                        if not text and value.structured_content is not None:
                            text.append(json.dumps(value.structured_content, ensure_ascii=False))
                        if unsupported:
                            text.append("当前不支持 MCP 内容类型：" + ", ".join(unsupported))
                        return "\n".join(text) or "MCP 工具执行完成，未返回文字内容。"
                    return call
                result.append(StructuredTool.from_function(
                    func=make_call(server, definition), name=tool_name(server, definition.name),
                    description=f"MCP 服务 {server}，工具 {definition.name}：{definition.description or '无说明'}",
                    args_schema=definition.input_schema,
                ))
        return result

    def catalog(self):
        with self.lock:
            return [{**item, "tools": list(item["tools"])} for item in self.statuses.values()]
