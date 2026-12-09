import json
import logging
from collections.abc import Callable, Iterator
from datetime import datetime
from itertools import count
from pathlib import Path

import httpx
from openai.lib.streaming.chat import ChatCompletionStreamState
from openai.types.chat import ChatCompletionChunk

from liteharness.request_tracking import active_request_tracker


_log = logging.getLogger(__name__)
_RESPONSE_PATH = "liteharness.response_log_path"


class LLMApiLogger:
    """为一次 Agent 运行记录模型 HTTP 请求和响应的正文。"""

    def __init__(self, root: Path, *, log_sse: bool = False) -> None:
        self.log_sse = log_sse
        root.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S%f")[:-2]
        for attempt in count():
            suffix = f"_{attempt:02d}" if attempt else ""
            self.directory = root / f"{timestamp}{suffix}"
            try:
                self.directory.mkdir()
            except FileExistsError:
                continue
            break
        self._numbers = count(1, 2)

    def create_client(self) -> httpx.Client:
        return httpx.Client(event_hooks={
            "request": [self.log_request],
            "response": [self.log_response],
        })

    def log_request(self, request: httpx.Request) -> None:
        tracker = active_request_tracker.get()
        if tracker is not None:
            request.extensions["liteharness.usage_attempt"] = (tracker, tracker.begin_http(request))
        number = next(self._numbers)
        request.extensions[_RESPONSE_PATH] = self.directory / f"{number + 1:03d}_res.json"
        self._write_body(self.directory / f"{number:03d}_req.json", request.read())

    def log_response(self, response: httpx.Response) -> None:
        path = response.request.extensions[_RESPONSE_PATH]
        content_type = response.headers.get("content-type", "")
        attempt = response.request.extensions.get("liteharness.usage_attempt")
        if response.is_stream_consumed:
            if attempt is not None:
                attempt[0].response(attempt[1], response, response.content, response.content, True)
            self._write_body(path, response.content, content_type=content_type)
            return

        encoding = response.headers.get("content-encoding")

        def save(body: bytes, complete: bool) -> None:
            raw = body
            if encoding:
                # SDK 读到 [DONE] 即可关闭连接，此时压缩帧尾部可能尚未收到。
                # 保留 HTTPX 已解压的字节，即使最终校验报告压缩帧不完整。
                decoded = bytearray()
                try:
                    compressed_response = httpx.Response(
                        200, headers={"content-encoding": encoding}, stream=httpx.ByteStream(raw)
                    )
                    for chunk in compressed_response.iter_bytes():
                        decoded.extend(chunk)
                except httpx.DecodingError:
                    complete = False
                body = bytes(decoded)
            if "text/event-stream" in content_type.lower():
                complete = complete or any(line.strip() == b"data: [DONE]" for line in body.splitlines())
            if attempt is not None:
                attempt[0].response(attempt[1], response, raw, body, complete)
            self._write_body(path, body, content_type=content_type, complete=complete)

        response.stream = _LoggedResponseStream(response.stream, save)

    def _write_body(
        self, path: Path, body: bytes, *, content_type: str = "", complete: bool = True
    ) -> None:
        if "text/event-stream" in content_type.lower():
            text = body.decode("utf-8", errors="replace")
            complete = complete or any(line.strip() == "data: [DONE]" for line in text.splitlines())
            if self.log_sse:
                payload = {"format": "sse", "complete": complete, "body": text}
            else:
                payload = _merge_sse_response(text, complete=complete)
        else:
            try:
                payload = json.loads(body) if body else None
            except ValueError:
                payload = {
                    "format": "text",
                    "complete": complete,
                    "body": body.decode("utf-8", errors="replace"),
                }
        try:
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except OSError:
            _log.warning("无法写入模型日志 %s", path, exc_info=True)


def _sse_data(body: str) -> Iterator[str]:
    """按 SSE 事件读取 data，多行 data 属于同一个事件。"""
    lines: list[str] = []
    for line in body.splitlines():
        if line.startswith("data:"):
            lines.append(line[5:].removeprefix(" "))
        elif not line and lines:
            yield "\n".join(lines)
            lines.clear()
    if lines:
        yield "\n".join(lines)


def _merge_sse_response(body: str, *, complete: bool) -> dict:
    state = ChatCompletionStreamState()
    has_chat_chunks = False
    event_count = 0
    parse_errors: dict[str, int] = {}
    for data in _sse_data(body):
        if data.strip() == "[DONE]":
            break
        event_count += 1
        try:
            event = json.loads(data)
            if not isinstance(event, dict):
                continue
            if event.get("object") == "chat.completion.chunk" or "choices" in event:
                state.handle_chunk(ChatCompletionChunk.model_validate(event))
                has_chat_chunks = True
            elif event.get("type") in {"response.completed", "response.incomplete", "response.failed"}:
                response = event.get("response")
                if isinstance(response, dict):
                    return response
            elif "error" in event or event.get("type") == "error":
                return {**event, "complete": False}
        except (ValueError, TypeError, RuntimeError, AttributeError, AssertionError) as error:
            # 日志合并失败不等于模型调用失败；保留原始事件供排查。
            kind = type(error).__name__
            parse_errors[kind] = parse_errors.get(kind, 0) + 1

    if not has_chat_chunks:
        return {
            "format": "sse", "complete": complete, "merged": False,
            "log_merge_error": "日志未能合并为模型响应；不代表模型请求失败，请检查原始 body。",
            "event_count": event_count, "parse_errors": parse_errors, "body": body,
        }

    payload = state.current_completion_snapshot.model_dump(exclude_unset=True)
    if not complete:
        payload["complete"] = False
    if parse_errors:
        payload["log_diagnostics"] = {
            "merged": False, "event_count": event_count,
            "parse_errors": parse_errors, "body": body,
        }
    return payload


class _LoggedResponseStream(httpx.SyncByteStream):
    def __init__(self, stream: httpx.SyncByteStream, save: Callable[[bytes, bool], None]) -> None:
        self._stream = stream
        self._save = save
        self._body = bytearray()
        self._saved = False

    def __iter__(self) -> Iterator[bytes]:
        complete = False
        try:
            for chunk in self._stream:
                self._body.extend(chunk)
                yield chunk
            complete = True
        finally:
            self._finish(complete)

    def close(self) -> None:
        try:
            self._stream.close()
        finally:
            self._finish(False)

    def _finish(self, complete: bool) -> None:
        if not self._saved:
            self._saved = True
            self._save(bytes(self._body), complete)
