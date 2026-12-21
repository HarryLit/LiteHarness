import asyncio
import json
import os
import queue
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.desktop.backend.runner import run


class Reader:
    def __init__(self):
        self.lines = queue.Queue()

    def readline(self, limit):
        return self.lines.get()


class Writer:
    def __init__(self):
        self.lines = queue.Queue()

    def write(self, line):
        self.lines.put(line)

    def flush(self):
        pass


class DesktopRunnerTests(unittest.IsolatedAsyncioTestCase):
    async def test_first_launch_has_builtins_and_does_not_inherit_generic_model_key(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"MODEL_API_KEY": "ambient-secret", "DEEPSEEK_API_KEY": "", "OPENAI_API_KEY": "", "DASHSCOPE_API_KEY": ""}), \
                patch("apps.desktop.backend.runner.CredentialStore") as credentials:
            credentials.return_value.read.return_value = None
            reader, writer = Reader(), Writer()
            task = asyncio.create_task(run(Path(directory), reader, writer))
            try:
                reader.lines.put(json.dumps({"id": "status", "type": "request", "request": {"path": "/api/desktop/status"}}).encode() + b"\n")
                messages = [json.loads(await asyncio.to_thread(writer.lines.get, True, 30)) for _ in range(3)]
                import base64
                self.assertEqual(json.loads(base64.b64decode(messages[1]["body"])), {"configured": True})
                self.assertNotEqual(os.environ.get("MODEL_API_KEY"), "ambient-secret")
                reader.lines.put(json.dumps({"id": "models", "type": "request", "request": {"path": "/api/models"}}).encode() + b"\n")
                catalog_messages = [json.loads(await asyncio.to_thread(writer.lines.get, True, 30)) for _ in range(3)]
                self.assertEqual(catalog_messages[0]["status"], 200)
                catalog = json.loads(base64.b64decode(catalog_messages[1]["body"]))
                self.assertEqual(len(catalog["providers"]), 3)
                self.assertTrue(all(not provider["available"] for provider in catalog["providers"]))
            finally:
                reader.lines.put(b"")
                await asyncio.wait_for(task, 30)
