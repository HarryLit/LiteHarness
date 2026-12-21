"""Multiplex ASGI responses over an already established private connection."""

import asyncio
import re

from .bridge import dispatch_request


class BridgeSession:
    def __init__(self, app, send, desktop_identity=None):
        self.app = app
        self.send = send
        self.desktop_identity = desktop_identity
        self.tasks = {}

    async def handle(self, message):
        identifier = message.get("id")
        if not isinstance(identifier, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", identifier):
            raise ValueError("Invalid request ID")
        kind = message.get("type")
        if kind == "cancel":
            task = self.tasks.get(identifier)
            if task is not None:
                task.cancel()
            return
        if kind != "request" or identifier in self.tasks or len(self.tasks) >= 32:
            raise ValueError("Invalid or duplicate request")
        task = asyncio.create_task(self._dispatch(identifier, message.get("request")))
        self.tasks[identifier] = task
        def remove_finished(finished):
            if self.tasks.get(identifier) is finished:
                self.tasks.pop(identifier, None)
        task.add_done_callback(remove_finished)

    async def _dispatch(self, identifier, request):
        async def emit(event):
            await self.send({"id": identifier, **event})

        try:
            if not isinstance(request, dict):
                raise ValueError("Invalid request")
            await dispatch_request(self.app, request, emit, self.desktop_identity)
            if self.tasks.get(identifier) is asyncio.current_task():
                self.tasks.pop(identifier, None)
            await self.send({"id": identifier, "type": "complete"})
        except asyncio.CancelledError:
            if self.tasks.get(identifier) is asyncio.current_task():
                self.tasks.pop(identifier, None)
            await self.send({"id": identifier, "type": "cancelled"})
            raise
        except Exception:
            # Neither request contents nor backend exception details leave this layer.
            if self.tasks.get(identifier) is asyncio.current_task():
                self.tasks.pop(identifier, None)
            await self.send({"id": identifier, "type": "error", "message": "Desktop request failed"})

    async def close(self):
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.tasks.clear()
