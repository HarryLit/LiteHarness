"""聊天展示记录独立于 LangGraph 执行检查点，按稳定游标分页。"""

import json
import sqlite3
import threading
from pathlib import Path
from liteharness.context_limits import normalize_window, normalize_reserve


class HistoryStore:
    def __init__(self, path: Path):
        self.connection = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self.lock = threading.RLock()
        with self.connection:
            self.connection.execute("PRAGMA journal_mode=WAL")
            self.connection.executescript("""
                CREATE TABLE IF NOT EXISTS history (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, thread_id TEXT NOT NULL,
                    message_id TEXT NOT NULL, payload TEXT NOT NULL, UNIQUE(thread_id,message_id));
                CREATE INDEX IF NOT EXISTS history_page ON history(thread_id,seq);
                CREATE TABLE IF NOT EXISTS archived_threads (thread_id TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS context_settings (
                    provider TEXT NOT NULL, model TEXT NOT NULL, context_window INTEGER,
                    output_reserve INTEGER NOT NULL DEFAULT 4096, PRIMARY KEY(provider,model));
            """)

    def append(self, thread_id, messages, *, overwrite=True):
        with self.lock, self.connection:
            self.connection.executemany("INSERT INTO history(thread_id,message_id,payload) VALUES(?,?,?) "
                                        + ("ON CONFLICT(thread_id,message_id) DO UPDATE SET payload=excluded.payload" if overwrite else "ON CONFLICT(thread_id,message_id) DO NOTHING"),
                                        [(thread_id, message["id"], json.dumps(message, ensure_ascii=False)) for message in messages])

    def migrated(self, thread_id):
        with self.lock:
            return self.connection.execute("SELECT 1 FROM archived_threads WHERE thread_id=?", (thread_id,)).fetchone() is not None

    def mark_migrated(self, thread_id):
        with self.lock, self.connection:
            self.connection.execute("INSERT OR IGNORE INTO archived_threads VALUES(?)", (thread_id,))

    def delete_thread(self, thread_id):
        with self.lock, self.connection:
            self.connection.execute("DELETE FROM history WHERE thread_id=?", (thread_id,))
            self.connection.execute("DELETE FROM archived_threads WHERE thread_id=?", (thread_id,))

    def page(self, thread_id, *, before=None, limit=50):
        with self.lock:
            rows = self.connection.execute("SELECT seq,payload FROM history WHERE thread_id=? AND seq<? ORDER BY seq DESC LIMIT ?",
                                           (thread_id, before if before is not None else 2**63 - 1, limit + 1)).fetchall()
        more = len(rows) > limit
        rows = rows[:limit]
        return {"messages": [json.loads(row[1]) for row in reversed(rows)],
                "next_before": rows[-1][0] if more else None}

    def user_index(self, thread_id):
        with self.lock:
            rows = self.connection.execute(
                "SELECT h.message_id, substr(json_extract(h.payload,'$.content'),1,240), "
                "json_array_length(json_extract(h.payload,'$.images')), "
                "(SELECT substr(json_extract(reply.payload,'$.content'),1,240) FROM history reply "
                "WHERE reply.thread_id=h.thread_id AND reply.seq>h.seq "
                "AND reply.seq<COALESCE((SELECT min(next.seq) FROM history next WHERE next.thread_id=h.thread_id "
                "AND next.seq>h.seq AND json_extract(next.payload,'$.role')='user'),9223372036854775807) "
                "AND json_extract(reply.payload,'$.role')='assistant' AND length(json_extract(reply.payload,'$.content'))>0 "
                "ORDER BY reply.seq LIMIT 1) "
                "FROM history h WHERE h.thread_id=? AND json_extract(h.payload,'$.role')='user' ORDER BY h.seq",
                (thread_id,)).fetchall()
        return [{"id": row[0], "preview": row[1] or "", "image_count": row[2] or 0,
                 "reply_preview": row[3] or ""} for row in rows]

    def window(self, thread_id, *, around=None, after=None, limit=50):
        with self.lock:
            if around is not None:
                target = self.connection.execute(
                    "SELECT seq FROM history WHERE thread_id=? AND message_id=? AND json_extract(payload,'$.role')='user'",
                    (thread_id, around)).fetchone()
                if target is None:
                    return None
                left = self.connection.execute(
                    "SELECT seq,payload FROM history WHERE thread_id=? AND seq<? ORDER BY seq DESC LIMIT ?",
                    (thread_id, target[0], limit // 2)).fetchall()
                right = self.connection.execute(
                    "SELECT seq,payload FROM history WHERE thread_id=? AND seq>=? ORDER BY seq LIMIT ?",
                    (thread_id, target[0], limit - len(left))).fetchall()
                rows = list(reversed(left)) + right
            else:
                rows = self.connection.execute(
                    "SELECT seq,payload FROM history WHERE thread_id=? AND seq>? ORDER BY seq LIMIT ?",
                    (thread_id, after, limit)).fetchall()
            if not rows:
                return {"messages": [], "next_before": None, "next_after": None}
            earlier = self.connection.execute("SELECT 1 FROM history WHERE thread_id=? AND seq<? LIMIT 1", (thread_id, rows[0][0])).fetchone()
            later = self.connection.execute("SELECT 1 FROM history WHERE thread_id=? AND seq>? LIMIT 1", (thread_id, rows[-1][0])).fetchone()
        return {"messages": [json.loads(row[1]) for row in rows],
                "next_before": rows[0][0] if earlier else None,
                "next_after": rows[-1][0] if later else None}

    def all(self, thread_id):
        with self.lock:
            rows = self.connection.execute("SELECT payload FROM history WHERE thread_id=? ORDER BY seq", (thread_id,)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def through_user_message(self, thread_id, message_id):
        with self.lock:
            rows = self.connection.execute(
                "SELECT payload FROM history WHERE thread_id=? AND seq<=(SELECT seq FROM history "
                "WHERE thread_id=? AND message_id=? AND json_extract(payload,'$.role')='user') ORDER BY seq",
                (thread_id, thread_id, message_id),
            ).fetchall()
        return [json.loads(row[0]) for row in rows]

    def search_threads(self, query: str):
        """每个会话只取最近一条命中的用户/助手消息，不加载整段历史。"""
        with self.lock:
            rows = self.connection.execute("""
                SELECT thread_id,
                       substr(json_extract(payload,'$.content'),
                              max(1,instr(lower(json_extract(payload,'$.content')),lower(?))-40),180) AS preview
                FROM history WHERE seq IN (
                    SELECT max(seq) FROM history
                    WHERE json_extract(payload,'$.role') IN ('user','assistant')
                      AND instr(lower(json_extract(payload,'$.content')),lower(?))>0
                    GROUP BY thread_id
                ) ORDER BY seq DESC
            """, (query, query)).fetchall()
        return {row[0]: row[1] for row in rows}

    def settings(self, provider, model, definition):
        with self.lock:
            row = self.connection.execute("SELECT context_window,output_reserve FROM context_settings WHERE provider=? AND model=?", (provider, model)).fetchone()
        maximum = definition.get("context_window")
        reserve = row[1] if row else definition.get("max_output_tokens", definition.get("output_reserve", 4096))
        window = normalize_window(row[0] if row else None, maximum)
        return {"context_window": window,
                "output_reserve": normalize_reserve(reserve, definition.get("max_output_tokens"), window)}

    def recent_usage(self, thread_id, limit=20):
        # 从独立历史读取，主动摘要不会清除已完成请求的用量统计。
        with self.lock:
            rows = self.connection.execute(
                "SELECT json_extract(payload,'$.request_usage') FROM history WHERE thread_id=? "
                "AND json_type(payload,'$.request_usage')='object' ORDER BY seq DESC LIMIT ?",
                (thread_id, limit)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def save_settings(self, provider, model, window, reserve):
        with self.lock, self.connection:
            self.connection.execute("INSERT INTO context_settings VALUES(?,?,?,?) ON CONFLICT(provider,model) DO UPDATE SET context_window=excluded.context_window,output_reserve=excluded.output_reserve", (provider, model, window, reserve))

    def close(self):
        self.connection.close()


def prune_checkpoints(saver, thread_id, keep=3):
    # 与当前安装的 SqliteSaver 表结构配套；通过 saver 锁同步其他会话的读写。
    with saver.cursor() as cursor:
        cursor.execute("DELETE FROM checkpoints WHERE thread_id=? AND checkpoint_id NOT IN "
                       "(SELECT checkpoint_id FROM checkpoints WHERE thread_id=? ORDER BY checkpoint_id DESC LIMIT ?)",
                       (thread_id, thread_id, keep))
        cursor.execute("DELETE FROM writes WHERE thread_id=? AND checkpoint_id NOT IN "
                       "(SELECT checkpoint_id FROM checkpoints WHERE thread_id=?)", (thread_id, thread_id))
        cursor.execute("UPDATE checkpoints SET parent_checkpoint_id=NULL WHERE thread_id=? AND parent_checkpoint_id NOT IN "
                       "(SELECT checkpoint_id FROM checkpoints WHERE thread_id=?)", (thread_id, thread_id))
