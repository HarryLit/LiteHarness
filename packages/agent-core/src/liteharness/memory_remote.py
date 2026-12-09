"""CLI shares the backend's Mem0 owner; it never opens the Qdrant directory."""

import os
from pathlib import Path

import httpx
from dotenv import dotenv_values

from liteharness.projects import DEFAULT_PROJECT_ID


class RemoteMemoryService:
    def __init__(self, root: Path):
        values = {**dotenv_values(root / ".env", encoding="utf-8-sig"), **os.environ}
        self.url = (values.get("MEMORY_SERVICE_URL") or "http://127.0.0.1:8000").rstrip("/")
        self.error = ""

    def _call(self, method, path, **kwargs):
        try:
            response = httpx.request(method, self.url + path, timeout=90, **kwargs)
            response.raise_for_status()
            self.error = ""
            return response.json()
        except (httpx.HTTPError, ValueError):
            self.error = "记忆服务不可用，请先启动 Web 后端；当前聊天可继续。"
            raise RuntimeError(self.error) from None

    def enabled(self):
        try:
            return self._call("GET", "/api/memory/settings")["enabled"]
        except RuntimeError:
            return False

    def apply_chat_memory(self, *, thread_id=None, message_id=None, **values):
        return self._call("POST", "/api/memory/chat-operation", json=values)

    def search(self, query="", *, project_id=None, include_global=False):
        result = []
        for scope in ([None, project_id] if include_global and project_id else [project_id]):
            result.extend(self._call("GET", "/api/memories", params={"query": query, **({"project_id": scope} if scope else {})}))
        return result

    def search_for_chat(self, query="", *, project_id=None, run_id=None):
        return self._call("POST", "/api/memory/chat-search", json={
            "query": query, "project_id": project_id, "run_id": run_id,
        })

    def core_snapshot(self, *, project_id=None):
        if project_id == DEFAULT_PROJECT_ID:
            project_id = None
        try:
            return self._call("GET", "/api/memory/core", params={"project_id": project_id} if project_id else {})["content"]
        except RuntimeError:
            return ""

    def recall(self, query, *, project_id=None, max_chars=4000):
        if project_id == DEFAULT_PROJECT_ID:
            project_id = None
        try:
            return self._call("GET", "/api/memory/recall", params={"query": query, "max_chars": max_chars, **({"project_id": project_id} if project_id else {})})
        except RuntimeError:
            return []

    def process_request(self, text, *, project_id=None, **kwargs):
        try:
            return self._call("POST", "/api/memory/requests", json={"text": text, "project_id": project_id})
        except RuntimeError:
            return {"state": "failed", "operations": [], "notice": self.error}

    def finish_run(self, run_id, *, successful=True):
        if run_id:
            try:
                self._call("POST", "/api/memory/finish", json={"run_id": run_id, "successful": successful})
            except RuntimeError:
                pass
