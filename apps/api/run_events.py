"""In-process output for independently reconnectable run subscribers."""

from collections import deque
from threading import Condition


TERMINAL_EVENTS = {"done", "error", "cancelled"}


class RunEvents:
    def __init__(self):
        self._ready = Condition()
        self._tail = deque(maxlen=256)
        self._sequence = 0
        self._start = {}
        self._permission_mode = None
        self._messages = {}
        self._chunks = {}
        self._replaced = set()
        self._notice = None
        self._terminal = None

    def publish(self, event):
        with self._ready:
            kind = event["type"]
            if kind == "start":
                if self._permission_mode is not None:
                    event = {**event, "permission_mode": self._permission_mode}
                self._start = event
                user = event["message"]
                self._messages[user["id"]] = user
            elif kind == "permission":
                self._permission_mode = event["permission_mode"]
                self._start = {**self._start, "permission_mode": self._permission_mode}
            elif kind == "progress":
                self._start = {**self._start, "run": event["run"]}
            elif kind == "delta" and (event["text"] or event["thinking"]):
                text, thinking = self._chunks.setdefault(event["message_id"], ([], []))
                if event["text"]:
                    text.append(event["text"])
                if event["thinking"]:
                    thinking.append(event["thinking"])
            elif kind in {"message", "tool_start", "tool_end"}:
                if replaced := event.get("replace_id"):
                    self._chunks.pop(replaced, None)
                    self._messages.pop(replaced, None)
                    self._replaced.add(replaced)
                message = event["message"]
                self._messages[message["id"]] = message
            elif kind == "tool_progress":
                identifier = event["message_id"]
                if message := self._messages.get(identifier):
                    self._messages[identifier] = {**message, "content": event["text"]}
            elif kind == "notice":
                self._notice = event
            elif kind in TERMINAL_EVENTS:
                self._terminal = event
            self._tail.append(event)
            self._sequence += 1
            self._ready.notify_all()

    def read(self, after):
        with self._ready:
            if after == self._sequence and self._terminal is None:
                self._ready.wait_for(lambda: self._sequence != after, timeout=0.5)
            if after is None or after < self._sequence - len(self._tail):
                messages = [*self._messages.values(), *(
                    {"id": identifier, "role": "assistant", "images": [], "status": "streaming",
                     "content": "".join(text), "thinking": "".join(thinking)}
                    for identifier, (text, thinking) in self._chunks.items()
                )]
                batch = [{**self._start, "type": "snapshot", "messages": messages,
                          "replaced_ids": sorted(self._replaced)}]
                if self._notice:
                    batch.append(self._notice)
                if self._terminal:
                    batch.append(self._terminal)
            else:
                batch = list(self._tail)[len(self._tail) - (self._sequence - after):]
            return self._sequence, batch
