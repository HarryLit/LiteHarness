import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from apps.api.history import HistoryStore
from apps.api.main import create_app
from liteharness.context_limits import context_steps
from liteharness.provider_adapter import load_providers_config
from test_agent import scripted_model


class ContextLimitsTests(unittest.TestCase):
    def test_remainder_merges_with_previous_step(self):
        self.assertEqual(context_steps(16384), [8192, 12288, 16384])
        self.assertEqual(context_steps(17000), [8192, 12288, 17000])
        self.assertEqual(context_steps(1000000)[-2:], [995328, 1000000])
        self.assertEqual(context_steps(1050000)[-2:], [1044480, 1050000])
        self.assertEqual(context_steps(1047576)[-2:], [1040384, 1047576])

    def test_all_catalog_models_have_verified_limits_and_valid_steps(self):
        count = 0
        for provider in load_providers_config().values():
            for model in provider["models"].values():
                count += 1
                maximum = model["context_window"]
                self.assertGreaterEqual(maximum, 4096)
                self.assertTrue(0 < model["max_output_tokens"] < maximum)
                self.assertTrue(model["limits_source"].startswith("https://"))
                steps = context_steps(maximum)
                self.assertEqual(steps[0], 8192)
                self.assertEqual(steps[-1], maximum)
                self.assertTrue(all(4096 <= b - a < 8192 for a, b in zip(steps, steps[1:])))
        self.assertEqual(count, 13)

    def test_legacy_null_and_arbitrary_windows_resolve_to_current_limits(self):
        with TemporaryDirectory() as directory:
            store = HistoryStore(Path(directory) / "history.sqlite")
            try:
                definition = {"context_window": 1000000, "max_output_tokens": 32768}
                self.assertEqual(store.settings("test", "m", definition), {
                    "context_window": 1000000, "output_reserve": 32768})
                store.save_settings("test", "m", None, 8192)
                self.assertEqual(store.settings("test", "m", definition)["context_window"], 1000000)
                store.save_settings("test", "m", 128000, 8192)
                self.assertEqual(store.settings("test", "m", definition), {
                    "context_window": 126976, "output_reserve": 8192})
                store.save_settings("test", "m", 2000000, 999999)
                self.assertEqual(store.settings("test", "m", definition), {
                    "context_window": 1000000, "output_reserve": 32768})
            finally:
                store.close()

    def test_new_conversation_defaults_bounds_isolation_reset_and_restart(self):
        with TemporaryDirectory() as directory, scripted_model([]) as (model, _):
            with TestClient(create_app(Path(directory), model=model)) as client:
                for provider, values in load_providers_config().items():
                    for name, definition in values["models"].items():
                        result = client.get("/api/context", params={"provider": provider, "model": name}).json()
                        self.assertEqual(result["context_window"], definition["context_window"])
                        self.assertEqual(result["output_reserve"], definition["max_output_tokens"])
                choice = {"provider": "openai", "model": "gpt-6.2-sol"}
                def read():
                    return client.get("/api/context", params=choice).json()
                for window in [4095, 4096, 8191, 8193, 1048576, 1050001]:
                    self.assertEqual(client.put("/api/context/settings", json={**choice, "context_window": window}).status_code, 422)
                self.assertEqual(client.put("/api/context/settings", json={**choice, "output_reserve": 128001}).status_code, 422)
                for invalid in [1, 4095, 4097, 128001]:
                    self.assertEqual(client.put("/api/context/settings", json={**choice, "output_reserve": invalid}).status_code, 422)
                # 等于或超过窗口时自动减少；较小的预留保留原值。
                for requested, expected in [(12288, 8192), (128000, 8192), (4096, 4096)]:
                    self.assertEqual(client.put("/api/context/settings", json={**choice, "context_window": 12288, "output_reserve": requested}).status_code, 200)
                    self.assertEqual(read()["output_reserve"], expected)
                self.assertEqual(client.put("/api/context/settings", json={**choice, "context_window": 8192}).status_code, 200)
                self.assertEqual(read()["context_window"], 8192)
                self.assertEqual(read()["output_reserve"], 4096)
                other = client.get("/api/context", params={**choice, "model": "gpt-6.2-astra"}).json()
                self.assertEqual(other["context_window"], 1050000)
                self.assertEqual(client.put("/api/context/settings", json={**choice, "context_window": 1050000}).status_code, 200)
                self.assertEqual(read()["context_window"], 1050000)
                client.put("/api/context/settings", json={**choice, "context_window": 8192, "output_reserve": 4096})
            with TestClient(create_app(Path(directory), model=model)) as client:
                self.assertEqual(read()["context_window"], 8192)
                self.assertEqual(read()["output_reserve"], 4096)
                self.assertEqual(client.put("/api/context/settings", json={**choice, "context_window": None, "output_reserve": None}).status_code, 200)
                self.assertEqual(read()["context_window"], 1050000)
                self.assertEqual(read()["output_reserve"], 128000)


if __name__ == "__main__":
    unittest.main()
