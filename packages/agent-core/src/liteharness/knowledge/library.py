from __future__ import annotations

import hashlib
import logging
import shutil
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Literal
from uuid import uuid4

from .retrieval import EmbeddingConfig, LibraryIndex, SearchMode
from .parsers import FILE_EXTENSIONS, ParseError, parse_document

log = logging.getLogger(__name__)
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_BATCH_FILES = 20
MAX_NOTE_LENGTH = 2000
SEARCH_RESULT_LIMIT = 4
SearchScope = Literal['project', 'global', 'all']


class LibraryError(ValueError):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


class DocumentLibrary:
    def __init__(self, data: Path, embedding: EmbeddingConfig | None = None):
        data.mkdir(parents=True, exist_ok=True)
        self.database = data / "library.sqlite"
        self.files = data / "library_files"
        self.index = LibraryIndex(data / "lancedb", embedding)
        self._lock = Lock()
        self._wake = Event()
        self._stop = Event()
        with self._db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(documents)")}
            if "library_id" in columns:
                if db.execute("SELECT 1 FROM documents LIMIT 1").fetchone():
                    raise RuntimeError("旧版资料库仍有文件，无法直接移除分库结构。")
                db.execute("DROP TABLE documents")
            db.execute("DROP TABLE IF EXISTS libraries")
            db.execute("""
                CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, digest TEXT NOT NULL,
                    size INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
                    error TEXT, body TEXT, index_version TEXT, project_id TEXT
                )
            """)
            columns = {row['name'] for row in db.execute('PRAGMA table_info(documents)')}
            if 'project_id' not in columns:
                db.execute('ALTER TABLE documents ADD COLUMN project_id TEXT')
            if 'note' not in columns:
                db.execute("ALTER TABLE documents ADD COLUMN note TEXT NOT NULL DEFAULT ''")
            # Old documents become global; remove the old cross-project digest constraint.
            if any(row['origin'] == 'u' for row in db.execute('PRAGMA index_list(documents)')):
                db.execute('''CREATE TABLE documents_scoped (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, digest TEXT NOT NULL,
                    size INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
                    error TEXT, body TEXT, index_version TEXT, project_id TEXT,
                    note TEXT NOT NULL DEFAULT ''
                )''')
                db.execute('''INSERT INTO documents_scoped
                    SELECT id, name, digest, size, status, error, body, index_version, project_id, note
                    FROM documents ORDER BY rowid''')
                db.execute('DROP TABLE documents')
                db.execute('ALTER TABLE documents_scoped RENAME TO documents')
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS documents_digest_scope ON documents(digest, COALESCE(project_id, ''))")
            db.execute('CREATE INDEX IF NOT EXISTS documents_project ON documents(project_id)')
            # The default conversation project represents global library ownership.
            for row in db.execute("SELECT id, digest FROM documents WHERE project_id='default'").fetchall():
                duplicate = db.execute('SELECT id FROM documents WHERE digest=? AND project_id IS NULL', (row['digest'],)).fetchone()
                if duplicate:
                    # Preserve source IDs and existing citations; remove the duplicate from retrieval.
                    db.execute("UPDATE documents SET status='deleting', body=NULL WHERE id=?", (row['id'],))
                else:
                    db.execute('UPDATE documents SET project_id=NULL WHERE id=?', (row['id'],))
            db.execute("CREATE INDEX IF NOT EXISTS documents_status ON documents(status)")
            db.execute("CREATE TABLE IF NOT EXISTS replaced_documents (id TEXT PRIMARY KEY)")
            db.execute("""
                UPDATE documents SET status='failed', error='上次处理被中断，请重试。'
                WHERE status IN ('pending', 'parsing', 'indexing')
            """)
        self._worker = Thread(target=self._work, name="library-import", daemon=True)
        self._worker.start()

    @contextmanager
    def _db(self):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            yield db

    def close(self):
        self._stop.set()
        self._wake.set()
        self._worker.join()

    def documents(self):
        with self._db() as db:
            return [dict(row) for row in db.execute("""
                SELECT id, name, size, note, NULLIF(project_id, 'default') AS project_id,
                       CASE WHEN status='available' AND index_version IS NOT ? THEN 'stale' ELSE status END AS status,
                       error FROM documents ORDER BY rowid
            """, (self.index.version,))]

    def upload(self, filename: str, content: bytes, *, replaces: str | None = None,
               project_id: str | None = None, note: str = ''):
        note = self.validate_note(note)
        project_id = None if project_id == 'default' else project_id
        name = filename.replace("\\", "/").rsplit("/", 1)[-1]
        if len(name) > 255 or Path(name).suffix.lower() not in FILE_EXTENSIONS:
            raise LibraryError("请选择 TXT、Markdown、PDF 或 DOCX 文件，文件名最多 255 个字符。")
        if len(content) > MAX_FILE_BYTES:
            raise LibraryError("单个文件不能超过 5 MB。", 413)
        digest = hashlib.sha256(content).hexdigest()
        with self._lock:
            with self._db() as db:
                if replaces:
                    original = self._require_document(db, replaces)
                    if original["status"] == "deleting":
                        raise LibraryError("此文件已移除。", 409)
                    project_id = None if original['project_id'] == 'default' else original['project_id']
                    note = original['note']
                duplicate = db.execute("SELECT name, status FROM documents WHERE digest=? AND project_id IS ?", (digest, project_id)).fetchone()
                if duplicate:
                    message = "请先完成上一次删除。" if duplicate["status"] == "deleting" else f"内容与「{duplicate['name']}」重复。"
                    raise LibraryError(message, 409)
                document_id = uuid4().hex
                path = self._source(document_id)
                try:
                    path.parent.mkdir(parents=True)
                    path.write_bytes(content)
                    db.execute("""
                        INSERT INTO documents (id, name, digest, size, project_id, note)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (document_id, name, digest, len(content), project_id, note))
                    if replaces:
                        db.execute("UPDATE documents SET status='deleting', body=NULL WHERE id=?", (replaces,))
                        db.execute("INSERT INTO replaced_documents (id) VALUES (?)", (replaces,))
                    db.commit()
                except (OSError, sqlite3.Error) as error:
                    shutil.rmtree(path.parent, ignore_errors=True)
                    log.exception("Could not store library document %s", document_id)
                    raise LibraryError("文件保存失败，请重试。", 500) from error
            if replaces:
                try:
                    self._cleanup_document(replaces)
                except LibraryError:
                    # The new version is already committed. The old version stays excluded from searches.
                    pass
        self._wake.set()
        return {"id": document_id, "name": name, "project_id": project_id, "note": note}

    @staticmethod
    def validate_note(note: str) -> str:
        if not isinstance(note, str) or len(note) > MAX_NOTE_LENGTH:
            raise LibraryError(f'备注最多 {MAX_NOTE_LENGTH} 个字符。')
        return note.strip()

    def set_note(self, document_id: str, note: str):
        note = self.validate_note(note)
        with self._lock, self._db() as db:
            document = self._require_document(db, document_id)
            if document['status'] == 'deleting':
                raise LibraryError('此文件已移除。', 409)
            db.execute('UPDATE documents SET note=? WHERE id=?', (note, document_id))
        return {'id': document_id, 'note': note}

    def set_project(self, document_id: str, project_id: str | None):
        project_id = None if project_id == 'default' else project_id
        with self._lock, self._db() as db:
            document = self._require_document(db, document_id)
            if document['status'] == 'deleting':
                raise LibraryError('此文件已移除。', 409)
            duplicate = db.execute('SELECT id FROM documents WHERE digest=? AND project_id IS ? AND id!=?',
                                   (document['digest'], project_id, document_id)).fetchone()
            if duplicate:
                raise LibraryError('目标归属中已有相同内容的文件。', 409)
            db.execute('UPDATE documents SET project_id=? WHERE id=?', (project_id, document_id))
        return {'id': document_id, 'project_id': project_id}

    def document_text(self, document_id: str):
        with self._db() as db:
            document = self._require_document(db, document_id)
            if document["status"] != "available":
                raise LibraryError("文件正文暂不可查看。", 409)
            return {"name": document["name"], "text": document["body"], "note": document['note']}

    def retry(self, document_id: str):
        with self._lock, self._db() as db:
            document = self._require_document(db, document_id)
            if document["status"] != "failed":
                raise LibraryError("只有处理失败的文件可以重试。", 409)
            db.execute("UPDATE documents SET status='pending', error=NULL WHERE id=?", (document_id,))
        self._wake.set()

    def retry_failed(self) -> int:
        with self._lock, self._db() as db:
            result = db.execute("""
                UPDATE documents SET status='pending', error=NULL
                WHERE status='failed'
            """)
        self._wake.set()
        return result.rowcount

    def reindex(self, *, only_stale: bool = False):
        with self._lock, self._db() as db:
            result = db.execute("""
                UPDATE documents SET status='pending', error=NULL
                WHERE status='available' AND (NOT ? OR index_version IS NOT ?)
            """, (only_stale, self.index.version))
        self._wake.set()
        return result.rowcount

    def source_status(self, document_id: str) -> str:
        with self._db() as db:
            if db.execute("SELECT 1 FROM replaced_documents WHERE id=?", (document_id,)).fetchone():
                return "updated"
            if db.execute("SELECT 1 FROM documents WHERE id=? AND status!='deleting'", (document_id,)).fetchone():
                return "current"
            return "deleted"

    @property
    def default_search_mode(self) -> SearchMode:
        return 'hybrid' if self.index.embedding else 'keyword'

    def search_for_agent(self, query: str, *, current_project_id: str = 'default',
                         scope: SearchScope = 'project', project_id: str | None = None,
                         include_global: bool = True, limit: int | None = SEARCH_RESULT_LIMIT,
                         recall_limit: int | None = None):
        if scope not in ('project', 'global', 'all'):
            raise LibraryError('检索范围有误。')
        if scope != 'project' and project_id is not None:
            raise LibraryError('仅 project 范围可以指定 project_id。')
        return self.search(query, limit=limit, recall_limit=recall_limit,
            project_id=(project_id or current_project_id) if scope == 'project' else None,
            include_global=include_global, global_only=scope == 'global')

    def search(self, query: str, mode: SearchMode | None = None, limit: int | None = SEARCH_RESULT_LIMIT, *,
               project_id: str | None = None, include_global: bool = True, global_only: bool = False,
               recall_limit: int | None = None):
        mode = mode or self.default_search_mode
        query = query.strip()
        if not 1 <= len(query) <= 500:
            raise LibraryError("请输入 1 到 500 个字符的检索词。")
        where, params = "status!='deleting'", []
        if project_id == 'default':
            project_id, global_only = None, True
        if global_only:
            where += ' AND project_id IS NULL'
        elif project_id is not None:
            where += ' AND (project_id=?' + (' OR project_id IS NULL)' if include_global else ')')
            params.append(project_id)
        try:
            with self._lock, self._db() as db:
                rows = db.execute(f'SELECT id, project_id, status, index_version, note FROM documents WHERE {where}', params).fetchall()
                owners = {row['id']: row['project_id'] for row in rows
                          if row['status'] == 'available' and row['index_version'] == self.index.version}
                if not owners:
                    if rows:
                        raise LibraryError('资料库暂无可检索的文件，请检查文件处理状态。', 409)
                    return []
                vector = self.index.query_vector(query, mode)
                hits = self.index.search(list(owners), query, vector, mode, limit, recall_limit=recall_limit)
                notes = {row['id']: row['note'] for row in rows}
                return [{**hit, 'project_id': owners[hit['document_id']], 'note': notes[hit['document_id']]} for hit in hits]
        except LibraryError:
            raise
        except Exception as error:
            log.warning("Library search failed (%s)", type(error).__name__)
            detail = "请先配置资料库的向量模型。" if mode != "keyword" and not self.index.embedding else "检索失败，请检查资料库索引和向量服务配置。"
            raise LibraryError(detail, 409) from error

    def delete_document(self, document_id: str):
        with self._lock:
            with self._db() as db:
                self._require_document(db, document_id)
                db.execute("UPDATE documents SET status='deleting', body=NULL, error=NULL WHERE id=?", (document_id,))
            self._cleanup_document(document_id)

    def _cleanup_document(self, document_id: str):
        try:
            self.index.delete_document(document_id)
        except Exception as error:
            log.warning("Library could not remove index (%s)", type(error).__name__)
            raise LibraryError("有索引未能删除，请重试。", 409) from error
        self._remove_tree(self._source(document_id).parent)
        with self._db() as db:
            db.execute("DELETE FROM documents WHERE id=?", (document_id,))

    @staticmethod
    def _remove_tree(path: Path):
        try:
            shutil.rmtree(path)
        except FileNotFoundError:
            if path.exists():
                raise LibraryError("有文件未能删除，请重试。", 409)
        except OSError as error:
            log.warning("Could not remove library files: %s", error)
            raise LibraryError("有文件未能删除，请重试。", 409) from error

    @staticmethod
    def _require_document(db, document_id: str):
        document = db.execute("SELECT * FROM documents WHERE id=?", (document_id,)).fetchone()
        if document is None:
            raise LibraryError("文件不存在。", 404)
        return document

    def _source(self, document_id: str) -> Path:
        return self.files / document_id / "original"

    def _work(self):
        while not self._stop.is_set():
            self._wake.clear()
            try:
                while not self._stop.is_set() and self._parse_next():
                    pass
            except sqlite3.Error:
                log.exception("Could not process the library import queue")
                self._wake.wait(1)
                continue
            if not self._stop.is_set():
                self._wake.wait()

    def _parse_next(self) -> bool:
        with self._lock, self._db() as db:
            item = db.execute("""
                SELECT id, name FROM documents WHERE status IN ('pending', 'parsing', 'indexing')
                ORDER BY rowid LIMIT 1
            """).fetchone()
            if item is None:
                return False
            db.execute("UPDATE documents SET status='parsing' WHERE id=?", (item["id"],))
        try:
            sections = parse_document(self._source(item["id"]), item["name"], self._stop.is_set)
            body = "\n\n".join(section.text for section in sections)
            if not body.strip():
                raise ParseError("文件没有可读取的正文。")
        except ParseError as error:
            self._mark_failed(item["id"], str(error))
            return True
        with self._lock, self._db() as db:
            changed = db.execute(
                "UPDATE documents SET status='indexing' WHERE id=? AND status='parsing'", (item["id"],)
            ).rowcount
        if not changed:
            return True
        try:
            rows = self.index.make_rows(item["id"], item["name"], sections, self._stop.is_set)
            with self._lock, self._db() as db:
                # Only publish while the document is still live. A delete can win during embedding.
                if db.execute("SELECT 1 FROM documents WHERE id=? AND status='indexing'", (item["id"],)).fetchone():
                    self.index.write(item["id"], rows)
                    db.execute("""
                        UPDATE documents SET status='available', error=NULL, body=?, index_version=? WHERE id=?
                    """, (body, self.index.version, item["id"]))
        except Exception as exc:
            log.warning("Library could not index %s (%s)", item["id"], type(exc).__name__)
            self._mark_failed(item["id"], "无法建立检索索引，请检查资料库配置后重试。")
        return True

    def _mark_failed(self, document_id: str, detail: str):
        with self._lock, self._db() as db:
            db.execute("""
                UPDATE documents SET status='failed', error=? WHERE id=? AND status IN ('parsing', 'indexing')
            """, (detail, document_id))
