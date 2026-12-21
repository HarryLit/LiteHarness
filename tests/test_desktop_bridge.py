import base64
import unittest
import asyncio
import json
import queue

from apps.desktop.backend.bridge import dispatch_request
from apps.desktop.backend.bridge_session import BridgeSession
from apps.desktop.backend.stdio import serve


class DesktopBridgeTests(unittest.IsolatedAsyncioTestCase):
    async def test_streaming_chunks_and_request_body(self):
        events = []

        async def app(scope, receive, send):
            self.assertIsNone(scope["client"])
            self.assertEqual(scope["query_string"], b"page=2")
            self.assertEqual((await receive())["body"], b"hello")
            await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
            await send({"type": "http.response.body", "body": b"one", "more_body": True})
            await send({"type": "http.response.body", "body": b"two", "more_body": False})

        async def emit(event):
            events.append(event)

        await dispatch_request(app, {"method": "POST", "path": "/api/chat?page=2",
                                     "body": base64.b64encode(b"hello").decode()}, emit)
        self.assertEqual([item["type"] for item in events], ["start", "body", "body"])
        self.assertEqual(base64.b64decode(events[1]["body"]), b"one")
        self.assertFalse(events[-1]["more"])

    async def test_rejects_remote_and_non_api_targets_and_forged_headers(self):
        async def unused(*args):
            self.fail("Application must not be called")

        async def emit(event):
            self.fail("No events expected")

        for request in ({"path": "http://example.com/api/test"}, {"path": "/etc/passwd"},
                        {"path": "/api/test", "headers": [["host", "localhost"]]},
                        {"path": "/api/test", "body": "!"}):
            with self.subTest(request=request), self.assertRaises(ValueError):
                await dispatch_request(unused, request, emit)

    async def test_session_cancels_a_running_stream(self):
        started = asyncio.Event()
        events = []

        async def app(scope, receive, send):
            started.set()
            await asyncio.Future()

        async def send(event):
            events.append(event)

        session = BridgeSession(app, send)
        await session.handle({"id": "one", "type": "request", "request": {"path": "/api/test"}})
        await started.wait()
        await session.handle({"id": "one", "type": "cancel"})
        await asyncio.gather(*list(session.tasks.values()), return_exceptions=True)
        self.assertIn({"id": "one", "type": "cancelled"}, events)
        await session.close()

    async def test_session_rejects_duplicate_request_ids(self):
        async def app(scope, receive, send):
            await asyncio.Future()

        async def send(event):
            pass

        session = BridgeSession(app, send)
        await session.handle({"id": "one", "type": "request", "request": {"path": "/api/test"}})
        with self.assertRaises(ValueError):
            await session.handle({"id": "one", "type": "request", "request": {"path": "/api/test"}})
        await session.close()

    async def test_completed_id_can_be_reused_immediately(self):
        calls = 0
        async def app(scope, receive, send):
            nonlocal calls
            calls += 1
            if calls == 2:
                await asyncio.Future()

        async def send(event):
            if event["type"] == "complete":
                await session.handle({"id": "one", "type": "request", "request": {"path": "/api/test"}})

        session = BridgeSession(app, send)
        await session.handle({"id": "one", "type": "request", "request": {"path": "/api/test"}})
        first = session.tasks["one"]
        await first
        await asyncio.sleep(0)
        self.assertEqual(calls, 2)
        self.assertIn("one", session.tasks)
        await session.close()

    async def test_private_stream_round_trip_and_disconnect(self):
        class Reader:
            def __init__(self):
                self.lines = queue.Queue()

            def readline(self, limit):
                return self.lines.get(timeout=5)

        class Writer:
            def __init__(self):
                self.lines = queue.Queue()

            def write(self, line):
                self.lines.put(line)

            def flush(self):
                pass

        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok", "more_body": False})

        reader, writer = Reader(), Writer()
        task = asyncio.create_task(serve(app, reader, writer))
        reader.lines.put(json.dumps({"id": "one", "type": "request", "request": {"path": "/api/test"}}).encode() + b"\n")
        messages = [json.loads(await asyncio.to_thread(writer.lines.get, True, 5)) for _ in range(3)]
        self.assertEqual([message["type"] for message in messages], ["start", "body", "complete"])
        reader.lines.put(b"")
        await asyncio.wait_for(task, 5)
