"""Per-attempt audit records and transactionally maintained session counters."""
import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone

from liteharness.context import request_usage
from liteharness.api_logger import _sse_data
from liteharness.request_tracking import active_request_tracker


COUNTERS = ("request_count", "input_tokens", "output_tokens", "cached_tokens", "cache_unknown_requests",
            "input_unknown_requests", "output_unknown_requests", "pending_requests")
COUNTER_COLUMNS = "thread_id,child_thread_id,status,input_tokens,output_tokens,cached_tokens"


def now():
    return datetime.now(timezone.utc).isoformat()


def usage_from_body(body):
    """Read usage directly, independently of the optional SSE message merger."""
    text = body.decode("utf-8", errors="replace")
    values = []
    try:
        values.append(json.loads(text))
    except ValueError:
        for data in _sse_data(text):
            try:
                values.append(json.loads(data))
            except ValueError:
                continue
    for value in reversed(values):
        if not isinstance(value, dict):
            continue
        response = value.get("response")
        raw = value.get("usage") or (response.get("usage") if isinstance(response, dict) else None)
        if isinstance(raw, dict):
            from langchain_core.messages import AIMessage
            return request_usage(AIMessage(content="", response_metadata={"usage": raw}))
    return None


def headers(values):
    # Preserve protocol headers but never persist reusable authentication secrets.
    return json.dumps([(key, "[REDACTED]" if key.lower() in {"authorization", "proxy-authorization", "x-api-key", "api-key", "cookie", "set-cookie"} else value)
                       for key, value in values.multi_items()], ensure_ascii=False)


def contribution(row):
    known_input = row["input_tokens"] is not None
    cached = row["cached_tokens"]
    return dict(zip(COUNTERS, (1, row["input_tokens"] or 0, row["output_tokens"] or 0,
                              cached or 0, int(cached is None), int(not known_input),
                              int(row["output_tokens"] is None), int(row["status"] == "pending"))))


class UsageLedger:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.connection = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self.connection.row_factory = sqlite3.Row
        with self.connection:
            self.connection.execute("PRAGMA journal_mode=WAL")
            self.connection.executescript("""
                CREATE TABLE IF NOT EXISTS model_requests (
                    id TEXT PRIMARY KEY, call_id TEXT NOT NULL, thread_id TEXT NOT NULL, run_id TEXT,
                    purpose TEXT NOT NULL, provider TEXT, model TEXT, started_at TEXT NOT NULL,
                    finished_at TEXT, status TEXT NOT NULL DEFAULT 'pending', error_type TEXT,
                    input_tokens INTEGER, output_tokens INTEGER, cached_tokens INTEGER,
                    cache_status TEXT NOT NULL DEFAULT 'unknown', usage_source TEXT,
                    capture_source TEXT NOT NULL DEFAULT 'model', method TEXT, url TEXT,
                    request_headers TEXT, request_body BLOB, response_status INTEGER,
                    response_headers TEXT, response_body BLOB, decoded_response_body BLOB,
                    response_complete INTEGER, message_id TEXT);
                CREATE INDEX IF NOT EXISTS requests_thread ON model_requests(thread_id,started_at,id);
                CREATE INDEX IF NOT EXISTS requests_pending ON model_requests(status);
                CREATE TABLE IF NOT EXISTS session_usage (
                    thread_id TEXT PRIMARY KEY, request_count INTEGER NOT NULL DEFAULT 0,
                    input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0,
                    cached_tokens INTEGER NOT NULL DEFAULT 0, cache_unknown_requests INTEGER NOT NULL DEFAULT 0,
                    input_unknown_requests INTEGER NOT NULL DEFAULT 0, output_unknown_requests INTEGER NOT NULL DEFAULT 0,
                    pending_requests INTEGER NOT NULL DEFAULT 0, historical_incomplete INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS usage_meta (key TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS deleted_usage_sessions (thread_id TEXT PRIMARY KEY);
            """)
            columns = {row[1] for row in self.connection.execute("PRAGMA table_info(model_requests)")}
            for name in ("child_thread_id", "root_run_id"):
                if name not in columns:
                    self.connection.execute(f"ALTER TABLE model_requests ADD COLUMN {name} TEXT")
            self.connection.execute("CREATE INDEX IF NOT EXISTS requests_child ON model_requests(child_thread_id,started_at,id)")
        with self.lock:
            for row in self.connection.execute("SELECT id FROM model_requests WHERE status='pending'").fetchall():
                self.update(row["id"], status="interrupted", finished_at=now())

    def _delta(self, thread_id, old, new):
        self.connection.execute("INSERT OR IGNORE INTO session_usage(thread_id,updated_at) VALUES(?,?)", (thread_id, now()))
        delta = [new.get(key, 0) - old.get(key, 0) for key in COUNTERS]
        self.connection.execute("UPDATE session_usage SET " + ",".join(f"{key}={key}+?" for key in COUNTERS) + ",updated_at=? WHERE thread_id=?", (*delta, now(), thread_id))

    def ensure_session(self, thread_id):
        with self.lock, self.connection:
            self.connection.execute("INSERT OR IGNORE INTO session_usage(thread_id,updated_at) SELECT ?,? WHERE NOT EXISTS(SELECT 1 FROM deleted_usage_sessions WHERE thread_id=?)", (thread_id, now(), thread_id))

    def begin(self, identifier, **values):
        with self.lock, self.connection:
            if self.connection.execute("SELECT 1 FROM deleted_usage_sessions WHERE thread_id IN (?,?)",
                                       (values["thread_id"], values.get("child_thread_id"))).fetchone():
                return
            fields = {"id": identifier, "started_at": now(), **values}
            cursor = self.connection.execute("INSERT OR IGNORE INTO model_requests(" + ",".join(fields) + ") VALUES(" + ",".join("?" for _ in fields) + ")", tuple(fields.values()))
            if cursor.rowcount:
                row = self.connection.execute(f"SELECT {COUNTER_COLUMNS} FROM model_requests WHERE id=?", (identifier,)).fetchone()
                self._delta(row["thread_id"], {}, contribution(row))
                if row["child_thread_id"]:
                    self._delta(row["child_thread_id"], {}, contribution(row))

    def update(self, identifier, **values):
        with self.lock, self.connection:
            row = self.connection.execute(f"SELECT {COUNTER_COLUMNS} FROM model_requests WHERE id=?", (identifier,)).fetchone()
            if row is None:
                return
            self.connection.execute("UPDATE model_requests SET " + ",".join(f"{key}=?" for key in values) + " WHERE id=?", (*values.values(), identifier))
            fresh = self.connection.execute(f"SELECT {COUNTER_COLUMNS} FROM model_requests WHERE id=?", (identifier,)).fetchone()
            self._delta(row["thread_id"], contribution(row), contribution(fresh))
            if row["child_thread_id"]:
                self._delta(row["child_thread_id"], contribution(row), contribution(fresh))

    @staticmethod
    def usage_fields(value, source):
        if value is None:
            return {}
        inputs, cached = value.get("input_tokens"), value.get("cached_tokens")
        if cached is not None and (inputs is None or cached > inputs):
            cached = None
        return dict(input_tokens=inputs, output_tokens=value.get("output_tokens"), cached_tokens=cached,
                    cache_status="unknown" if cached is None else "reported", usage_source=source)

    def usage(self, identifier, value, source):
        fields = self.usage_fields(value, source)
        if fields:
            self.update(identifier, **fields)

    def summary(self, thread_id):
        # A single primary-key lookup; never aggregate the audit table here.
        with self.lock:
            row = self.connection.execute("SELECT * FROM session_usage WHERE thread_id=?", (thread_id,)).fetchone()
        result = dict(row) if row else {**dict.fromkeys(COUNTERS, 0), "historical_incomplete": False}
        result["historical_incomplete"] = bool(result["historical_incomplete"])
        result["uncached_tokens"] = result["input_tokens"] - result["cached_tokens"]
        result["cache_hit_rate"] = result["cached_tokens"] / result["input_tokens"] if result["input_tokens"] else 0
        return result

    def migrate(self, history):
        with self.lock, self.connection:
            if self.connection.execute("SELECT 1 FROM usage_meta WHERE key='history-v1'").fetchone():
                return
            for row in history.connection.execute("SELECT thread_id,message_id,payload FROM history ORDER BY seq"):
                item = json.loads(row["payload"] if isinstance(row, sqlite3.Row) else row[2])
                value = item.get("request_usage")
                if not isinstance(value, dict):
                    continue
                thread, message = row[0], row[1]
                identifier = "legacy-" + uuid.uuid5(uuid.NAMESPACE_URL, thread + ":" + message).hex
                self.begin(identifier, call_id=identifier, thread_id=thread, purpose="legacy", provider=value.get("provider"), model=value.get("model"),
                           status="complete", capture_source="legacy", message_id=message, finished_at=now())
                self.usage(identifier, value, "history")
                self.connection.execute("UPDATE session_usage SET historical_incomplete=1 WHERE thread_id=?", (thread,))
            self.connection.execute("INSERT OR IGNORE INTO usage_meta VALUES('history-v1')")

    def delete(self, thread_id):
        with self.lock, self.connection:
            self.connection.execute("INSERT OR IGNORE INTO deleted_usage_sessions VALUES(?)", (thread_id,))
            for row in self.connection.execute(f"SELECT {COUNTER_COLUMNS} FROM model_requests WHERE child_thread_id=?", (thread_id,)):
                self._delta(row["thread_id"], contribution(row), {})
            self.connection.execute("DELETE FROM model_requests WHERE thread_id=? OR child_thread_id=?", (thread_id, thread_id))
            self.connection.execute("DELETE FROM session_usage WHERE thread_id=?", (thread_id,))

    def invoke(self, call, *, thread_id, run_id=None, child_thread_id=None, root_run_id=None,
               purpose="chat", provider=None, model=None, inputs=None):
        tracker = AttemptTracker(self, dict(thread_id=thread_id, run_id=run_id, child_thread_id=child_thread_id,
            root_run_id=root_run_id, purpose=purpose, provider=provider, model=model), inputs)
        token = active_request_tracker.set(tracker)
        try:
            result = call()
            tracker.finish(result)
            return result
        except BaseException as error:
            tracker.fail(type(error).__name__)
            raise
        finally:
            active_request_tracker.reset(token)

    def close(self):
        self.connection.close()


class AttemptTracker:
    def __init__(self, store, identity, inputs):
        self.store, self.identity, self.inputs = store, identity, inputs
        self.call_id = uuid.uuid4().hex
        self.ids = []

    def begin_http(self, request):
        identifier = uuid.uuid4().hex
        self.ids.append(identifier)
        self.store.begin(identifier, call_id=self.call_id, **self.identity, capture_source="http", method=request.method,
                         url=str(request.url), request_headers=headers(request.headers), request_body=request.read())
        return identifier

    def response(self, identifier, response, raw, decoded, complete):
        self.store.update(identifier, response_status=response.status_code, response_headers=headers(response.headers),
                          response_body=raw, decoded_response_body=decoded, response_complete=int(complete),
                          status="complete" if complete and response.status_code < 400 else "failed" if response.status_code >= 400 else "interrupted", finished_at=now(),
                          **self.store.usage_fields(usage_from_body(decoded), "http_response"))

    def fallback(self):
        if not self.ids:
            self.ids.append(self.call_id)
            self.store.begin(self.call_id, call_id=self.call_id, **self.identity, request_body=json.dumps(self.inputs, ensure_ascii=False, default=str).encode(), capture_source="model")
        return self.ids[-1]

    def finish(self, result):
        identifier = self.fallback()
        with self.store.lock:
            row = self.store.connection.execute("SELECT usage_source,capture_source FROM model_requests WHERE id=?", (identifier,)).fetchone()
        if row is None:
            return
        if row["usage_source"] is None:
            self.store.usage(identifier, request_usage(result), "model_response")
        if row["capture_source"] == "model":
            self.store.update(identifier, response_body=result.model_dump_json().encode(), status="complete", response_complete=1, finished_at=now(), message_id=result.id)
        else:
            self.store.update(identifier, message_id=result.id)
        self._close_pending("failed", "NoResponse")

    def _close_pending(self, status, error=None):
        with self.store.lock:
            pending = [row["id"] for identifier in self.ids for row in self.store.connection.execute("SELECT id FROM model_requests WHERE id=? AND status='pending'", (identifier,))]
        for identifier in pending:
            self.store.update(identifier, status=status, error_type=error, finished_at=now())

    def fail(self, error):
        identifier = self.fallback()
        self.store.update(identifier, status="cancelled" if error == "RunCancelled" else "failed", error_type=error, finished_at=now())
        self._close_pending("failed", error)
