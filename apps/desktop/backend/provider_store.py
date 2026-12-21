"""Desktop-only provider catalogue. Secrets must never be supplied to this store."""

import json
import sqlite3
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from .provider_config import DesktopModel, DesktopProvider, validate_provider


class ProviderStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        with self._db:
            self._db.execute("""CREATE TABLE IF NOT EXISTS desktop_providers (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, base_url TEXT NOT NULL,
                auth_mode TEXT NOT NULL, models_json TEXT NOT NULL)""")
            columns = {row[1] for row in self._db.execute("PRAGMA table_info(desktop_providers)")}
            if "builtin_provider" not in columns:
                self._db.execute("ALTER TABLE desktop_providers ADD COLUMN builtin_provider TEXT NOT NULL DEFAULT ''")

    def close(self):
        self._db.close()

    def save(self, provider: DesktopProvider, identifier: str | None = None) -> str:
        validate_provider(provider)
        identifier = identifier or uuid4().hex
        if len(identifier) != 32 or any(c not in "0123456789abcdef" for c in identifier):
            raise ValueError("供应商 ID 无效。")
        models = json.dumps([asdict(item) for item in provider.models], ensure_ascii=False)
        with self._db:
            self._db.execute("""INSERT INTO desktop_providers (id, name, base_url, auth_mode, models_json, builtin_provider) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET name=excluded.name, base_url=excluded.base_url,
                auth_mode=excluded.auth_mode, models_json=excluded.models_json, builtin_provider=excluded.builtin_provider""",
                (identifier, provider.name.strip(), provider.base_url.strip(), provider.auth_mode, models, provider.builtin_provider))
        return identifier

    def get(self, identifier: str) -> DesktopProvider | None:
        row = self._db.execute("SELECT name, base_url, auth_mode, models_json, builtin_provider FROM desktop_providers WHERE id=?",
                               (identifier,)).fetchone()
        if row is None:
            return None
        models = tuple(DesktopModel(model_id=item["model_id"], name=item["name"],
                                    thinking_levels=tuple(item["thinking_levels"]))
                       for item in json.loads(row[3]))
        return validate_provider(DesktopProvider(row[0], row[1], models, row[2], row[4]))

    def list_ids(self) -> list[str]:
        return [row[0] for row in self._db.execute("SELECT id FROM desktop_providers ORDER BY rowid")]

    def ensure_builtins(self):
        """Keep existing IDs and credentials while filling in missing built-in providers."""
        from .settings_api import PRESETS, preset_provider

        existing = {}
        for identifier in self.list_ids():
            provider = self.get(identifier)
            if provider.builtin_provider:
                existing.setdefault(provider.builtin_provider, []).append(identifier)
        for name in PRESETS:
            identifiers = existing.get(name, [])
            if not identifiers:
                self.save(preset_provider(name))
            else:
                # Model definitions live in code; update them without changing credential IDs.
                for identifier in identifiers:
                    self.save(preset_provider(name), identifier)

    def delete(self, identifier: str) -> bool:
        with self._db:
            return self._db.execute("DELETE FROM desktop_providers WHERE id=?", (identifier,)).rowcount > 0
