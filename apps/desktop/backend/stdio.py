"""Length-limited JSON-lines protocol over inherited private standard streams."""

import asyncio
import json

from .bridge import MAX_BODY_BYTES
from .bridge_session import BridgeSession

MAX_LINE_BYTES = ((MAX_BODY_BYTES + 2) // 3) * 4 + 32768


async def serve(app, reader, writer, desktop_identity=None):
    lock = asyncio.Lock()

    async def send(message):
        encoded = (json.dumps(message, ensure_ascii=True, separators=(",", ":")) + "\n").encode("ascii")
        async with lock:
            await asyncio.to_thread(writer.write, encoded)
            await asyncio.to_thread(writer.flush)

    session = BridgeSession(app, send, desktop_identity)
    try:
        while True:
            line = await asyncio.to_thread(reader.readline, MAX_LINE_BYTES + 1)
            if not line:
                break
            if len(line) > MAX_LINE_BYTES or not line.endswith(b"\n"):
                break
            try:
                message = json.loads(line)
                if not isinstance(message, dict):
                    raise ValueError("Invalid message")
                await session.handle(message)
            except (ValueError, UnicodeError, json.JSONDecodeError):
                # Malformed input invalidates the connection; do not echo it.
                break
    finally:
        await session.close()
