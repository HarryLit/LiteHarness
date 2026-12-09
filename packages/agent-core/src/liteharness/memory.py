"""Legacy SQLite importer and model tools. Runtime facts are owned by Mem0."""

import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from langchain_core.tools import ToolException, tool

from liteharness.projects import DEFAULT_PROJECT_ID


class MemoryStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as connection, connection:
            # 同一事务迁移旧主键；旧记录保留为全局记忆，空字符串仅作 SQLite 内部作用域键。
            connection.execute("BEGIN IMMEDIATE")
            columns = {row[1] for row in connection.execute("PRAGMA table_info(memories)")}
            if columns and "project_id" not in columns:
                connection.execute("ALTER TABLE memories RENAME TO memories_legacy")
            connection.execute("""CREATE TABLE IF NOT EXISTS memories (
                user_id TEXT NOT NULL, project_id TEXT NOT NULL DEFAULT '',
                key TEXT NOT NULL, content TEXT NOT NULL,
                updated_at TEXT NOT NULL, PRIMARY KEY(user_id, project_id, key))""")
            if columns and "project_id" not in columns:
                connection.execute("INSERT INTO memories SELECT user_id,'',key,content,updated_at FROM memories_legacy")
                connection.execute("DROP TABLE memories_legacy")
            connection.execute("CREATE TABLE IF NOT EXISTS memory_settings (user_id TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 1)")

    def enabled(self, *, user_id: str = "local") -> bool:
        with closing(self.connect()) as connection:
            row = connection.execute("SELECT enabled FROM memory_settings WHERE user_id=?", (user_id,)).fetchone()
        return bool(row[0]) if row else True

    def set_enabled(self, enabled: bool, *, user_id: str = "local") -> None:
        with closing(self.connect()) as connection, connection:
            connection.execute("INSERT INTO memory_settings VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET enabled=excluded.enabled", (user_id, int(enabled)))

    def connect(self):
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        return connection

    def search(self, query: str = "", *, user_id: str = "local", project_id: str | None = None, include_global: bool = False) -> list[dict]:
        scope = project_id or ""
        with closing(self.connect()) as connection:
            rows = connection.execute("SELECT key,content,updated_at,project_id FROM memories WHERE user_id=? AND (project_id=? OR (? AND project_id='')) ORDER BY project_id,key", (user_id, scope, bool(include_global))).fetchall()
        return [{**dict(row), "project_id": row["project_id"] or None} for row in rows if not query or query.casefold() in (row["key"] + " " + row["content"]).casefold()]

    def search_for_chat(self, query="", *, project_id=None, run_id=None):
        return [row for row in self.search(query, project_id=project_id, include_global=True)
                if row.get("state", "active") == "active"][:20]

    def save(self, key: str, content: str, *, user_id: str = "local", project_id: str | None = None) -> dict:
        key, content = key.strip(), content.strip()
        if not key or len(key) > 100 or not content or len(content) > 2000:
            raise ValueError("偏好键须为 1～100 字符，内容须为 1～2000 字符。")
        timestamp = datetime.now(timezone.utc).isoformat()
        with closing(self.connect()) as connection, connection:
            connection.execute("INSERT INTO memories(user_id,project_id,key,content,updated_at) VALUES(?,?,?,?,?) ON CONFLICT(user_id,project_id,key) DO UPDATE SET content=excluded.content,updated_at=excluded.updated_at", (user_id, project_id or "", key, content, timestamp))
        return {"key": key, "content": content, "updated_at": timestamp, "project_id": project_id or None}

    def delete(self, key: str, *, user_id: str = "local", project_id: str | None = None) -> bool:
        with closing(self.connect()) as connection, connection:
            return connection.execute("DELETE FROM memories WHERE user_id=? AND project_id=? AND key=?", (user_id, project_id or "", key)).rowcount > 0


def create_memory_tools(store, request_text: str, *, project_id=None, thread_id=None,
                        run_id=None, message_id=None, enabled=None):
    if enabled is None:
        enabled = store.enabled()
    if not enabled:
        return []
    if project_id == DEFAULT_PROJECT_ID:
        project_id = None
    def require_enabled():
        if not store.enabled():
            raise ToolException("长期记忆已关闭或服务不可用。")

    def apply(action, evidence, scope, **values):
        require_enabled()
        try:
            return store.apply_chat_memory(
                action=action, request_text=request_text, evidence=evidence, scope=scope,
                project_id=project_id, thread_id=thread_id, run_id=run_id,
                message_id=message_id, **values,
            )
        except ValueError as error:
            raise ToolException(str(error)) from error
        except Exception as error:
            if action == "save":
                raise ToolException("记忆没有保存成功。") from error
            raise ToolException("记忆操作未完成。") from error

    @tool
    def search_memory(query: str = "") -> list[dict]:
        """检索全局与当前项目已生效的长期记忆，返回 ID、分类和范围。"""
        require_enabled()
        try:
            return store.search_for_chat(query, project_id=project_id, run_id=run_id)
        except Exception as error:
            raise ToolException("记忆检索不可用，请检查设置。") from error

    @tool
    def save_memory(key: str, content: str, evidence: str, scope: Literal["project", "global"],
                    category: Literal["preference", "fact", "convention", "decision", "path"] = "fact") -> dict:
        """仅本轮明确要求长期记住或更正时调用。evidence 是本轮用户授权与事实的原文片段，content 是完整的长期事实；逐字要求则原样填写。更正已有事实请复用检索得到的 ID，新增使用稳定键。"""
        return apply("save", evidence, scope, key=key, content=content, category=category)

    @tool
    def delete_memory(key: str, evidence: str, scope: Literal["project", "global"]) -> dict:
        """仅本轮明确要求忘记时调用。先检索确定的记忆 ID 填入 key，evidence 引用本轮用户的忘记要求。"""
        return apply("delete", evidence, scope, key=key)

    @tool
    def propose_memory(evidence: str, scope: Literal["project", "global"],
                       category: Literal["preference", "fact", "convention", "decision", "path"],
                       conflict_id: str | None = None) -> dict:
        """提交本轮用户亲述的长期信息作为候选。本轮成功结束后后台才提取，返回候选不代表已保存。evidence 须为连续原文；有已知冲突时提供旧条目 ID。跳过临时、敏感、否定保存和含糊内容；明确要求保存时用 save_memory。"""
        return apply("queue", evidence, scope, category=category, conflict_id=conflict_id)

    tools = [save_memory, search_memory, delete_memory, propose_memory]
    if project_id is None:
        for memory_tool in tools:
            memory_tool.description += " 当前对话仅有全局记忆范围。"
    return tools
