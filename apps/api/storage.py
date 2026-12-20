from __future__ import annotations

import sqlite3
import threading
import uuid
import json
from datetime import datetime, timezone
from pathlib import Path
from liteharness.progress import finish_steps
from liteharness.projects import DEFAULT_PROJECT_ID, DEFAULT_PROJECT_NAME
from liteharness.subagents import MAX_AGENT_LAYERS


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ThreadStore:
    def __init__(self, path: Path) -> None:
        self.connection = sqlite3.connect(path, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.connection:
            self.connection.execute("PRAGMA journal_mode=WAL")
            self.connection.execute("""
                CREATE TABLE IF NOT EXISTS threads (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'idle', active_run_id TEXT
                )
            """)
            self.connection.execute("""
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, thread_id TEXT NOT NULL, message_id TEXT,
                    started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL
                )
            """)
            self.connection.execute("""CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY, name TEXT NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
            if "project_id" not in {row[1] for row in self.connection.execute("PRAGMA table_info(threads)")}:
                self.connection.execute("ALTER TABLE threads ADD COLUMN project_id TEXT")
            if "project_id" not in {row[1] for row in self.connection.execute("PRAGMA table_info(runs)")}:
                self.connection.execute("ALTER TABLE runs ADD COLUMN project_id TEXT")
            if "folders_json" not in {row[1] for row in self.connection.execute("PRAGMA table_info(projects)")}:
                self.connection.execute("ALTER TABLE projects ADD COLUMN folders_json TEXT NOT NULL DEFAULT '[]'")
            if "workspace_folders" not in {row[1] for row in self.connection.execute("PRAGMA table_info(threads)")}:
                self.connection.execute("ALTER TABLE threads ADD COLUMN workspace_folders TEXT")
            if "project_locked" not in {row[1] for row in self.connection.execute("PRAGMA table_info(threads)")}:
                self.connection.execute("ALTER TABLE threads ADD COLUMN project_locked INTEGER NOT NULL DEFAULT 0")
                self.connection.execute("UPDATE threads SET project_locked=1 WHERE EXISTS(SELECT 1 FROM runs WHERE runs.thread_id=threads.id)")
            columns = {row[1] for row in self.connection.execute("PRAGMA table_info(threads)")}
            if "use_library" not in columns:
                self.connection.execute("ALTER TABLE threads ADD COLUMN use_library INTEGER NOT NULL DEFAULT 0")
            if "pinned" not in columns:
                self.connection.execute("ALTER TABLE threads ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0")
            for name, definition in {
                "parent_thread_id": "TEXT", "root_thread_id": "TEXT",
                "agent_mode": "TEXT", "agent_layer": "INTEGER NOT NULL DEFAULT 1",
            }.items():
                if name not in columns:
                    self.connection.execute(f"ALTER TABLE threads ADD COLUMN {name} {definition}")
            self.connection.execute("CREATE INDEX IF NOT EXISTS threads_parent ON threads(parent_thread_id)")
            if "library_ids_json" in columns:
                self.connection.execute("UPDATE threads SET use_library=(json_array_length(library_ids_json) > 0)")
                self.connection.execute("ALTER TABLE threads DROP COLUMN library_ids_json")
            if "library_id" in columns:
                self.connection.execute("ALTER TABLE threads DROP COLUMN library_id")
            self.connection.execute("CREATE INDEX IF NOT EXISTS runs_thread ON runs(thread_id)")
            self.connection.execute("CREATE INDEX IF NOT EXISTS threads_project ON threads(project_id, updated_at)")
            timestamp = now()
            self.connection.execute(
                "INSERT OR IGNORE INTO projects(id,name,created_at,updated_at,folders_json) VALUES(?,?,?,?,?)",
                (DEFAULT_PROJECT_ID, DEFAULT_PROJECT_NAME, timestamp, timestamp, "[]"),
            )
            self.connection.execute("UPDATE threads SET project_id=? WHERE project_id IS NULL OR project_id=''", (DEFAULT_PROJECT_ID,))
            self.connection.execute("UPDATE runs SET project_id=? WHERE project_id IS NULL OR project_id=''", (DEFAULT_PROJECT_ID,))
            if "elapsed_ms" not in {row[1] for row in self.connection.execute("PRAGMA table_info(runs)")}:
                self.connection.execute("ALTER TABLE runs ADD COLUMN elapsed_ms INTEGER")
            if "plan_json" not in {row[1] for row in self.connection.execute("PRAGMA table_info(runs)")}:
                self.connection.execute("ALTER TABLE runs ADD COLUMN plan_json TEXT")
            for row in self.connection.execute("SELECT id,plan_json FROM runs WHERE finished_at IS NULL AND status='running' AND plan_json IS NOT NULL").fetchall():
                steps = finish_steps(json.loads(row["plan_json"]), "后端重启，步骤执行中断，结果尚未确认。")
                self.connection.execute("UPDATE runs SET plan_json=? WHERE id=?", (json.dumps(steps, ensure_ascii=False), row["id"]))
            self.connection.execute(
                "UPDATE runs SET status='interrupted' WHERE finished_at IS NULL AND status='running'",
            )
            self.connection.execute(
                "UPDATE threads SET status='interrupted', active_run_id=NULL "
                "WHERE active_run_id IS NOT NULL"
            )

    def projects(self) -> list[dict]:
        with self.lock:
            return [self.decode_project(row) for row in self.connection.execute("SELECT * FROM projects ORDER BY (id='default') DESC,created_at,id")]

    def project(self, identifier: str) -> dict | None:
        with self.lock:
            row = self.connection.execute("SELECT * FROM projects WHERE id=?", (identifier,)).fetchone()
        return self.decode_project(row) if row else None

    @staticmethod
    def decode_project(row):
        value = dict(row)
        value["folders"] = json.loads(value.pop("folders_json"))
        return value

    def create_project(self, name: str, folders: list[str] | None = None) -> dict:
        identifier, timestamp = uuid.uuid4().hex, now()
        with self.lock, self.connection:
            self.connection.execute("INSERT INTO projects(id,name,created_at,updated_at,folders_json) VALUES(?,?,?,?,?)", (identifier, name, timestamp, timestamp, json.dumps(folders or [])))
        return self.project(identifier)

    def rename_project(self, identifier: str, name: str, folders: list[str] | None = None) -> dict | None:
        if identifier == DEFAULT_PROJECT_ID and (name != DEFAULT_PROJECT_NAME or folders):
            raise ValueError("默认项目使用固定名称和默认 workspace 文件夹。")
        with self.lock, self.connection:
            self.connection.execute("UPDATE projects SET name=?,updated_at=? WHERE id=?", (name, now(), identifier))
            if folders is not None:
                self.connection.execute("UPDATE projects SET folders_json=? WHERE id=?", (json.dumps(folders), identifier))
        return self.project(identifier)

    def create(self, project_id: str | None = None, *, use_library: bool = False) -> dict:
        project_id = project_id or DEFAULT_PROJECT_ID
        identifier, timestamp = uuid.uuid4().hex, now()
        with self.lock, self.connection:
            if project_id is not None and not self.project(project_id):
                raise ValueError("项目不存在。")
            self.connection.execute(
                "INSERT INTO threads(id,title,created_at,updated_at,project_id,use_library) VALUES(?,?,?,?,?,?)",
                (identifier, "新对话", timestamp, timestamp, project_id, int(use_library)),
            )
        return self.get(identifier)

    def get(self, identifier: str) -> dict | None:
        with self.lock:
            row = self.connection.execute("SELECT * FROM threads WHERE id=?", (identifier,)).fetchone()
            return self.decode_thread(row) if row is not None else None

    def create_child(self, parent_id, mode, folders):
        identifier, timestamp = uuid.uuid4().hex, now()
        with self.lock, self.connection:
            parent = self.get(parent_id)
            if parent is None or parent["agent_layer"] >= MAX_AGENT_LAYERS:
                raise ValueError("最多三层 Agent（含主 Agent）。")
            self.connection.execute(
                "INSERT INTO threads(id,title,created_at,updated_at,project_id,use_library,"
                "workspace_folders,project_locked,parent_thread_id,root_thread_id,agent_mode,agent_layer) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (identifier, "新对话", timestamp, timestamp, parent["project_id"], parent["use_library"],
                 json.dumps(folders), 1, parent_id, parent["root_thread_id"] or parent_id, mode, parent["agent_layer"] + 1),
            )
        return self.get(identifier)

    def descendants(self, identifier):
        with self.lock:
            rows = self.connection.execute(
                "WITH RECURSIVE tree(id) AS (SELECT id FROM threads WHERE parent_thread_id=? "
                "UNION ALL SELECT t.id FROM threads t JOIN tree ON t.parent_thread_id=tree.id) "
                "SELECT DISTINCT id FROM tree", (identifier,),
            ).fetchall()
            return [row["id"] for row in rows]

    def set_library_usage(self, identifier: str, enabled: bool) -> dict | None:
        with self.lock, self.connection:
            self.connection.execute("UPDATE threads SET use_library=? WHERE id=?", (int(enabled), identifier))
            return self.get(identifier)

    def set_pinned(self, identifier: str, pinned: bool) -> dict | None:
        with self.lock, self.connection:
            cursor = self.connection.execute("UPDATE threads SET pinned=? WHERE id=? AND parent_thread_id IS NULL", (int(pinned), identifier))
            return self.get(identifier) if cursor.rowcount else None

    def list(self, *, project_id: str | None = None, filter_project: bool = False) -> list[dict]:
        if filter_project:
            project_id = project_id or DEFAULT_PROJECT_ID
        with self.lock:
            rows = self.connection.execute("SELECT * FROM threads WHERE parent_thread_id IS NULL" + (" AND project_id IS ?" if filter_project else "") + " ORDER BY updated_at DESC", (project_id,) if filter_project else ()).fetchall()
            return [self.decode_thread(row) for row in rows]

    def decode_thread(self, row):
        value = dict(row)
        value["use_library"] = bool(value["use_library"])
        value["pinned"] = bool(value["pinned"])
        value["workspace_folders"] = json.loads(value["workspace_folders"]) if value["workspace_folders"] else None
        value["project_locked"] = bool(value["project_locked"])
        return value

    def freeze_folders(self, identifier, folders, *, lock=False):
        with self.lock, self.connection:
            self.connection.execute("UPDATE threads SET workspace_folders=COALESCE(workspace_folders,?),project_locked=MAX(project_locked,?) WHERE id=?", (json.dumps(folders), int(lock), identifier))

    def move(self, identifier: str, project_id: str | None) -> dict | None:
        project_id = project_id or DEFAULT_PROJECT_ID
        with self.lock, self.connection:
            if project_id is not None and not self.project(project_id):
                raise ValueError("项目不存在。")
            row = self.get(identifier)
            if row and (row["active_run_id"] or row["project_locked"]):
                raise RuntimeError("会话已产生交互，不能更换项目。")
            self.connection.execute("UPDATE threads SET project_id=?,updated_at=? WHERE id=?", (project_id, now(), identifier))
        return self.get(identifier)

    def rename(self, identifier: str, title: str) -> dict | None:
        with self.lock, self.connection:
            self.connection.execute("UPDATE threads SET title=? WHERE id=?", (title, identifier))
        return self.get(identifier)

    def delete(self, identifier: str) -> bool:
        with self.lock, self.connection:
            result = self.connection.execute("DELETE FROM threads WHERE id=? AND active_run_id IS NULL", (identifier,))
            if result.rowcount:
                self.connection.execute("DELETE FROM runs WHERE thread_id=?", (identifier,))
            return result.rowcount == 1

    def reserve(self, identifier: str, run_id: str, title: str, message_id: str | None = None, started_at: str | None = None, folders: list[str] | None = None) -> bool:
        with self.lock, self.connection:
            timestamp = now()
            result = self.connection.execute(
                "UPDATE threads SET active_run_id=?,status='running',project_locked=1,updated_at=?,"
                "title=CASE WHEN title='新对话' THEN ? ELSE title END "
                "WHERE id=? AND active_run_id IS NULL",
                (run_id, timestamp, title[:50], identifier),
            )
            if result.rowcount == 1:
                if folders:
                    self.connection.execute("UPDATE threads SET workspace_folders=COALESCE(workspace_folders,?) WHERE id=?", (json.dumps(folders), identifier))
                self.connection.execute(
                    "INSERT INTO runs(id,thread_id,message_id,started_at,status,project_id) VALUES(?,?,?,?,?,?)",
                    (run_id, identifier, message_id, started_at or timestamp, "running", self.get(identifier)["project_id"]),
                )
        return result.rowcount == 1

    def finish(self, identifier: str, run_id: str, status: str, elapsed_ms: int | None = None) -> None:
        with self.lock, self.connection:
            timestamp = now()
            self.connection.execute(
                "UPDATE threads SET status=?,active_run_id=NULL,updated_at=? WHERE id=? AND active_run_id=?",
                (status, timestamp, identifier, run_id),
            )
            self.connection.execute(
                "UPDATE runs SET status=?,finished_at=?,elapsed_ms=? WHERE id=? AND thread_id=? AND finished_at IS NULL",
                (status, timestamp, elapsed_ms, run_id, identifier),
            )

    def run(self, run_id: str) -> dict | None:
        with self.lock:
            row = self.connection.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        return self.decode_run(row) if row else None

    @staticmethod
    def decode_run(row) -> dict:
        value = dict(row)
        value["plan"] = json.loads(value.pop("plan_json") or "[]")
        return value

    def set_plan(self, run_id: str, steps: list[dict]) -> None:
        with self.lock, self.connection:
            result = self.connection.execute(
                "UPDATE runs SET plan_json=? WHERE id=? AND finished_at IS NULL AND status IN ('running','stopping')",
                (json.dumps(steps, ensure_ascii=False), run_id),
            )
            if result.rowcount != 1:
                raise ValueError("任务已结束或不存在。")

    def runs_for_thread(self, identifier: str) -> dict[str, dict]:
        with self.lock:
            rows = self.connection.execute("SELECT * FROM runs WHERE thread_id=? AND message_id IS NOT NULL", (identifier,)).fetchall()
        return {row["message_id"]: self.decode_run(row) for row in rows}

    def stopping(self, identifier: str, run_id: str) -> None:
        with self.lock, self.connection:
            self.connection.execute(
                "UPDATE threads SET status='stopping' WHERE id=? AND active_run_id=?",
                (identifier, run_id),
            )

    def close(self) -> None:
        self.connection.close()
