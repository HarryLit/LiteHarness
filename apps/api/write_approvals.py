"""In-memory approvals for one root run and its delegated work."""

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


class WriteApprovals:
    def __init__(self):
        self.lock = threading.Lock()
        self.pending: dict[str, PendingApproval] = {}
        self.directories: set[tuple[Path, str]] = set()

    def ask(self, operation, target, *, child, stopped, command=None):
        if stopped():
            raise ValueError("任务已停止。")
        entry = PendingApproval(operation, target, child, command)
        with self.lock:
            if command is None and (target.parent, operation) in self.directories:
                return
            self.pending[entry.id] = entry
        deadline = time.monotonic() + 120
        try:
            while not entry.ready.wait(0.2):
                if stopped() or time.monotonic() >= deadline:
                    raise ValueError("授权已取消或超时。")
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
            if entry is None or entry.decision is not None or (decision == "directory" and entry.command is not None):
                return False
            if decision == "directory":
                self.directories.add((entry.target.parent, entry.operation))
            entry.decision = decision
            entry.ready.set()
            return True
