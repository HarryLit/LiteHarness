import unittest
import tempfile
from pathlib import Path

from apps.desktop.backend.provider_config import DesktopModel, DesktopProvider, validate_provider
from apps.desktop.backend.provider_store import ProviderStore


class DesktopProviderConfigTests(unittest.TestCase):
    def test_first_model_is_default_and_custom_thinking_is_allowed(self):
        provider = DesktopProvider("Example", "https://example.com/v1", (
            DesktopModel("first", thinking_levels=("low", "custom")), DesktopModel("second")))
        self.assertEqual(validate_provider(provider).default_model, "first")

    def test_invalid_inputs_are_rejected(self):
        model = DesktopModel("model")
        cases = [DesktopProvider(" ", "https://example.com", (model,)),
                 DesktopProvider("x", "https://secret@example.com", (model,)),
                 DesktopProvider("x", "http://example.com:99999", (model,)),
                 DesktopProvider("x", "https://example.com", ()),
                 DesktopProvider("x", "https://example.com", (model, model)),
                 DesktopProvider("x", "https://example.com", (DesktopModel("x", thinking_levels=("low", "low")),)),
                 DesktopProvider("x", "https://example.com", (model,), "unsupported")]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValueError):
                validate_provider(case)

    def test_provider_persists_and_update_keeps_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "providers.sqlite"
            store = ProviderStore(path)
            original = DesktopProvider("Example", "https://example.com/v1", (DesktopModel("one"),))
            identifier = store.save(original)
            updated = DesktopProvider("Updated", "http://localhost:11434/v1", (
                DesktopModel("two", thinking_levels=("low", "custom")),), "none")
            self.assertEqual(store.save(updated, identifier), identifier)
            store.close()
            store = ProviderStore(path)
            try:
                self.assertEqual(store.get(identifier), updated)
                self.assertEqual(store.list_ids(), [identifier])
                self.assertTrue(store.delete(identifier))
                self.assertIsNone(store.get(identifier))
                self.assertFalse(store.delete(identifier))
            finally:
                store.close()

    def test_invalid_update_does_not_modify_saved_provider(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProviderStore(Path(directory) / "providers.sqlite")
            try:
                provider = DesktopProvider("Example", "https://example.com/v1", (DesktopModel("one"),))
                identifier = store.save(provider)
                with self.assertRaises(ValueError):
                    store.save(DesktopProvider("", "https://example.com", ()), identifier)
                self.assertEqual(store.get(identifier), provider)
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
