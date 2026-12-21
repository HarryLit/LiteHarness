"""Persistent non-secret Desktop service settings."""

import sqlite3
from pathlib import Path

from .service_config import EmbeddingSettings, validate_embedding


class SettingsStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        with self._db:
            self._db.execute("""CREATE TABLE IF NOT EXISTS desktop_service_settings (
                id INTEGER PRIMARY KEY CHECK (id = 1), bocha_enabled INTEGER NOT NULL,
                embedding_enabled INTEGER NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL,
                base_url TEXT NOT NULL, dimensions INTEGER, request_dimensions INTEGER NOT NULL)""")

    def close(self):
        self._db.close()

    def get(self) -> tuple[bool, EmbeddingSettings]:
        row = self._db.execute("SELECT bocha_enabled, embedding_enabled, provider, model, base_url, dimensions, request_dimensions FROM desktop_service_settings WHERE id=1").fetchone()
        if row is None:
            return False, EmbeddingSettings()
        return bool(row[0]), EmbeddingSettings(bool(row[1]), row[2], row[3], row[4], row[5], bool(row[6]))

    def save(self, bocha_enabled: bool, embedding: EmbeddingSettings):
        if not isinstance(bocha_enabled, bool):
            raise ValueError("联网搜索状态无效。")
        validate_embedding(embedding)
        with self._db:
            self._db.execute("""INSERT INTO desktop_service_settings VALUES (1, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET bocha_enabled=excluded.bocha_enabled,
                embedding_enabled=excluded.embedding_enabled, provider=excluded.provider,
                model=excluded.model, base_url=excluded.base_url, dimensions=excluded.dimensions,
                request_dimensions=excluded.request_dimensions""",
                (bocha_enabled, embedding.enabled, embedding.provider, embedding.model,
                 embedding.base_url, embedding.dimensions, embedding.request_dimensions))
