import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from apps.desktop.backend.service_config import EmbeddingSettings, index_fingerprint, validate_embedding
from apps.desktop.backend.settings_store import SettingsStore


class DesktopServiceConfigTests(unittest.TestCase):
    def test_disabled_service_needs_no_configuration(self):
        self.assertEqual(validate_embedding(EmbeddingSettings()), EmbeddingSettings())

    def test_local_embedding_and_index_identity(self):
        settings = EmbeddingSettings(True, "ollama", "bge-m3", "http://127.0.0.1:11434/v1", 1024)
        self.assertEqual(validate_embedding(settings), settings)
        self.assertEqual(index_fingerprint(settings), index_fingerprint(replace(settings, base_url=settings.base_url + "/")))
        self.assertNotEqual(index_fingerprint(settings), index_fingerprint(replace(settings, dimensions=512)))

    def test_invalid_configuration_is_rejected(self):
        settings = EmbeddingSettings(True, "custom", "model", "https://example.com/v1", 1024)
        for bad in (replace(settings, dimensions=True), replace(settings, dimensions=0),
                    replace(settings, base_url="https://user:secret@example.com"),
                    replace(settings, base_url="https://api.deepseek.com/v1"),
                    replace(settings, provider="deepseek"), replace(settings, model=" ")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_embedding(bad)

    def test_settings_survive_restart_and_invalid_updates_do_not_apply(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "settings.sqlite"
            store = SettingsStore(path)
            settings = EmbeddingSettings(True, "ollama", "bge-m3", "http://localhost:11434/v1", 1024)
            self.assertEqual(store.get(), (False, EmbeddingSettings()))
            store.save(True, settings)
            with self.assertRaises(ValueError):
                store.save(False, replace(settings, dimensions=0))
            store.close()
            store = SettingsStore(path)
            try:
                self.assertEqual(store.get(), (True, settings))
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
