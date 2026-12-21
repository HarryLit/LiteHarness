"""Opt-in Windows smoke test for the actual PyInstaller sidecar and Credential Manager."""

import base64
import json
import os
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from apps.desktop.backend.credentials import CredentialStore


@unittest.skipUnless(os.name == "nt" and os.environ.get("LITEHARNESS_TEST_PACKAGED_DESKTOP") == "1",
                     "requires an explicitly enabled Windows packaged-sidecar test")
class DesktopPackagedSmokeTests(unittest.TestCase):
    def test_preset_key_round_trip_in_packaged_sidecar(self):
        root = Path(__file__).resolve().parents[1]
        executable = root / "apps/desktop/sidecar/liteharness-backend/liteharness-backend.exe"
        self.assertTrue(executable.is_file(), "Build the Desktop sidecar first")
        with tempfile.TemporaryDirectory() as directory:
            env = dict(os.environ, LOCALAPPDATA=directory)
            process = subprocess.Popen([str(executable)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL, env=env)
            try:
                body = base64.b64encode(json.dumps({"api_key": "temporary-smoke-test"}).encode()).decode()
                message = {"id": "test", "type": "request", "request": {"method": "POST",
                    "path": "/api/desktop/provider-presets/deepseek",
                    "headers": [["content-type", "application/json"]], "body": body}}
                process.stdin.write((json.dumps(message) + "\n").encode())
                process.stdin.flush()
                events = []
                while True:
                    line = process.stdout.readline()
                    self.assertTrue(line, "Packaged sidecar exited before responding")
                    event = json.loads(line)
                    events.append(event)
                    if event["type"] in {"complete", "error"}:
                        break
                start = next((e for e in events if e["type"] == "start"), {})
                self.assertEqual(start.get("status"), 200)
                payload = b"".join(base64.b64decode(e["body"]) for e in events if e["type"] == "body")
                self.assertTrue(json.loads(payload)["key_configured"])
                self.assertNotIn(b"temporary-smoke-test", payload)
            finally:
                process.stdin.close()
                try:
                    process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                process.stdout.close()
                database = Path(directory) / "LiteHarness/desktop-providers.sqlite"
                if database.exists():
                    with closing(sqlite3.connect(database)) as db:
                        identifiers = [row[0] for row in db.execute("SELECT id FROM desktop_providers")]
                    for identifier in identifiers:
                        CredentialStore().delete("provider-" + identifier)
