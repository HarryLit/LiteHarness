"""Private ASGI transport primitives for a future Desktop parent process.

This module does not open a socket or grant the caller Desktop permissions.
The parent process is responsible for establishing a private channel.
"""

import base64
import binascii
from urllib.parse import urlsplit


MAX_BODY_BYTES = 16 * 1024 * 1024
MAX_PATH_LENGTH = 8192
ALLOWED_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}


async def dispatch_request(app, request, emit, desktop_identity=None):
    """Send an HTTP-like request to ASGI and emit response chunks as they arrive."""
    method = request.get("method", "GET")
    target = request.get("path", "")
    if method not in ALLOWED_METHODS or not isinstance(target, str) or len(target) > MAX_PATH_LENGTH:
        raise ValueError("Invalid request")
    parts = urlsplit(target)
    if parts.scheme or parts.netloc or parts.fragment or not parts.path.startswith("/api/"):
        raise ValueError("Only relative API paths are accepted")
    try:
        raw_body = request.get("body", "")
        if not isinstance(raw_body, str) or len(raw_body) > ((MAX_BODY_BYTES + 2) // 3) * 4:
            raise ValueError("Request body too large")
        body = base64.b64decode(raw_body, validate=True)
    except (binascii.Error, TypeError) as exc:
        raise ValueError("Invalid request body") from exc
    if len(body) > MAX_BODY_BYTES:
        raise ValueError("Request body too large")
    headers = []
    input_headers = request.get("headers", [])
    if not isinstance(input_headers, list) or len(input_headers) > 8:
        raise ValueError("Invalid headers")
    for pair in input_headers:
        if not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(x, str) for x in pair):
            raise ValueError("Invalid headers")
        name, value = pair
        if name.lower() not in {"content-type", "accept", "last-event-id"} or len(value) > 4096 or "\n" in value or "\r" in value:
            raise ValueError("Header not allowed")
        try:
            headers.append((name.lower().encode("ascii"), value.encode("latin-1")))
        except UnicodeEncodeError as exc:
            raise ValueError("Invalid header encoding") from exc
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
             "scheme": "desktop", "path": parts.path, "raw_path": parts.path.encode("utf-8"),
             "query_string": parts.query.encode("utf-8"), "headers": headers, "client": None, "server": None}
    if desktop_identity is not None:
        scope["liteharness.desktop_identity"] = desktop_identity
    sent_body = False

    async def receive():
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": body, "more_body": False}
        # ASGI applications may wait for disconnect concurrently with streaming.
        import asyncio
        await asyncio.Future()

    async def send(message):
        if message["type"] == "http.response.start":
            await emit({"type": "start", "status": message["status"],
                        "headers": [[k.decode("latin-1"), v.decode("latin-1")] for k, v in message.get("headers", [])]})
        elif message["type"] == "http.response.body":
            await emit({"type": "body", "body": base64.b64encode(message.get("body", b"")).decode("ascii"),
                        "more": message.get("more_body", False)})

    await app(scope, receive, send)
