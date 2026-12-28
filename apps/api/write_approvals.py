"""Pending requests belong to a run. Reusable grants belong to a conversation."""

import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class PendingApproval:
    operation: str
    target: Path
    child: bool
    command: list[str] | None
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    ready: threading.Event = field(default_factory=threading.Event)
    decision: str | None = None

    def public(self):
        return {"id": self.id, "operation": self.operation, "target": str(self.target),
                "child": self.child, "command": self.command}

    def grant_key(self):
        if self.command is not None:
            return self.operation, self.target, tuple(self.command)
        return self.operation, self.target.parent, None


class WriteApprovals:
    def __init__(self, grants=None):
        self.lock = threading.Lock()
        self.pending: dict[str, PendingApproval] = {}
        self.grants = grants if grants is not None else set()

    def ask(self, operation, target, *, child, stopped, command=None, full_access=lambda: False):
        if stopped():
            raise ValueError("任务已停止。")
        entry = PendingApproval(operation, target, child, command)
        with self.lock:
            if full_access() or entry.grant_key() in self.grants:
                return
            self.pending[entry.id] = entry
        deadline = time.monotonic() + 120
        try:
            while not entry.ready.wait(0.2):
                if stopped() or time.monotonic() >= deadline:
                    raise ValueError("授权已取消或超时。")
                with self.lock:
                    if entry.decision is None and full_access():
                        entry.decision = "once"
                        return
            if stopped() or entry.decision == "deny":
                raise ValueError("操作未获授权。")
        finally:
            with self.lock:
                self.pending.pop(entry.id, None)

    def list_pending(self):
        with self.lock:
            return [entry.public() for entry in self.pending.values() if entry.decision is None]

    def decide(self, identifier, decision):
        with self.lock:
            entry = self.pending.get(identifier)
            if entry is None or entry.decision is not None:
                return False
            if decision == "conversation":
                key = entry.grant_key()
                self.grants.add(key)
                matching = [item for item in self.pending.values() if item.decision is None and item.grant_key() == key]
            else:
                matching = [entry]
            for item in matching:
                item.decision = decision
                item.ready.set()
            return True
