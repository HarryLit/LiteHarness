"""Deterministic SDK boundary for application tests; never contacts a provider."""

import json
import uuid
from copy import deepcopy
from pathlib import Path


class FakeMem0:
    def __init__(self, root: Path, embedding=None):
        self.path = root / "data" / "test-memory.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.rows = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.add_calls = []
        self.fail_after_write = False

    def _flush(self):
        self.path.write_text(json.dumps(self.rows), encoding="utf-8")

    def get(self, identifier):
        return deepcopy(self.rows.get(identifier))

    def get_all(self, *, filters, top_k=20):
        rows = [deepcopy(row) for row in self.rows.values() if all(row.get(k, row.get("metadata", {}).get(k)) == v for k, v in filters.items())]
        return {"results": rows[:top_k]}

    def search(self, query, *, filters, top_k=20, **kwargs):
        return {"results": [{**r, "score": 1.0} for r in self.get_all(filters=filters, top_k=top_k)["results"]]}

    def add(self, messages, *, user_id, infer=True, metadata=None, run_id=None):
        self.add_calls.append({"text": messages, "user_id": user_id, "infer": infer, "run_id": run_id})
        content = messages if isinstance(messages, str) else messages[0]["content"]
        row = {"id": str(uuid.uuid4()), "memory": content, "user_id": user_id,
               "metadata": metadata or {}, "created_at": "2026-12-04T00:00:00+00:00", "run_id": run_id}
        self.rows[row["id"]] = row
        self._flush()
        if self.fail_after_write:
            raise TimeoutError("simulated uncertain write")
        return {"results": [deepcopy(row)]}

    def update(self, identifier, *, text=None, metadata=None):
        if text is not None:
            self.rows[identifier]["memory"] = text
        self.rows[identifier]["metadata"].update(metadata or {})
        self._flush()

    def delete(self, identifier):
        del self.rows[identifier]
        self._flush()

    def close(self):
        pass


def no_intent(instruction, data):
    return {"operations": [], "automatic": [], "clarification": ""}


def intent_router(outputs):
    iterator = iter(outputs)
    def route(instruction, data):
        output = next(iterator)
        return output(data) if callable(output) else output
    return route
