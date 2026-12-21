import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi import FastAPI

from apps.desktop.backend.provider_store import ProviderStore
from apps.desktop.backend.settings_api import router
from apps.desktop.backend.settings_store import SettingsStore


class FakeCredentials:
    def __init__(self):
        self.values = {}

    def read(self, key):
        return self.values.get(key)

    def save(self, key, value):
        self.values[key] = value

    def delete(self, key):
        return self.values.pop(key, None) is not None


class DesktopSettingsApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_embedding_accepts_environment_credentials_without_exposing_them(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProviderStore(Path(directory) / "providers.sqlite")
            services = SettingsStore(Path(directory) / "settings.sqlite")
            credentials = FakeCredentials()
            app = FastAPI()
            app.include_router(router(store, credentials, services, {"DASHSCOPE_API_KEY": "env-secret"}))
            try:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://desktop") as client:
                    data = {"enabled": True, "provider": "dashscope", "model": "text-embedding-v4",
                            "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "dimensions": 1024}
                    response = await client.put("/api/desktop/services/embedding", json=data)
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertNotIn("env-secret", response.text)
                    self.assertEqual(response.json()["embedding_environment_keys"], ["DASHSCOPE_API_KEY"])
                    self.assertIsNone(credentials.read("embedding"))
                    response = await client.put("/api/desktop/services/embedding", json={**data, "provider": "openai"})
                    self.assertEqual(response.status_code, 422)
            finally:
                services.close()
                store.close()

    async def test_clear_saved_keys_without_changing_other_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProviderStore(Path(directory) / "providers.sqlite")
            services = SettingsStore(Path(directory) / "settings.sqlite")
            credentials = FakeCredentials()
            app = FastAPI()
            app.include_router(router(store, credentials, services))
            try:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://desktop") as client:
                    provider = (await client.post("/api/desktop/provider-presets/openai", json={"api_key": "provider-secret"})).json()
                    response = await client.delete(f"/api/desktop/providers/{provider['id']}/key")
                    self.assertEqual(response.status_code, 200)
                    self.assertFalse(response.json()["key_configured"])
                    self.assertEqual(store.get(provider["id"]).name, provider["name"])
                    self.assertEqual((await client.delete("/api/desktop/providers/missing/key")).status_code, 404)
                    await client.put("/api/desktop/services/search", json={"enabled": True, "api_key": "search-secret"})
                    response = await client.delete("/api/desktop/services/search/key")
                    self.assertEqual(response.status_code, 200)
                    self.assertFalse(response.json()["bocha_key_configured"])
                    self.assertTrue(response.json()["bocha_enabled"])
                    credentials.save("embedding", "embedding-secret")
                    response = await client.delete("/api/desktop/services/embedding/key")
                    self.assertFalse(response.json()["embedding_key_configured"])
                    self.assertEqual((await client.delete("/api/desktop/services/unknown/key")).status_code, 404)
            finally:
                services.close()
                store.close()

    async def test_builtins_are_seeded_without_replacing_existing_ids_or_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            from apps.desktop.backend.settings_api import preset_provider
            store = ProviderStore(Path(directory) / "providers.sqlite")
            credentials = FakeCredentials()
            try:
                existing = store.save(preset_provider("openai"))
                credentials.save("provider-" + existing, "existing-key")
                store.ensure_builtins()
                store.ensure_builtins()
                identifiers = store.list_ids()
                self.assertEqual(len(identifiers), 3)
                self.assertEqual(store.get(existing).builtin_provider, "openai")
                self.assertEqual(credentials.read("provider-" + existing), "existing-key")
                app = FastAPI()
                app.include_router(router(store, credentials))
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://desktop") as client:
                    response = await client.get("/api/desktop/providers")
                    self.assertEqual({p["builtin_provider"] for p in response.json()}, {"deepseek", "openai", "dashscope"})
                    self.assertEqual({p["builtin_provider"]: p["api_key_env"] for p in response.json()},
                                     {"deepseek": "DEEPSEEK_API_KEY", "openai": "OPENAI_API_KEY", "dashscope": "DASHSCOPE_API_KEY"})
                    self.assertEqual((await client.delete(f"/api/desktop/providers/{existing}")).status_code, 422)
                    self.assertEqual(credentials.read("provider-" + existing), "existing-key")
            finally:
                store.close()

    async def test_search_and_embedding_can_be_saved_independently(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProviderStore(Path(directory) / "providers.sqlite")
            services = SettingsStore(Path(directory) / "settings.sqlite")
            credentials = FakeCredentials()
            app = FastAPI()
            app.include_router(router(store, credentials, services))
            try:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://desktop") as client:
                    response = await client.put("/api/desktop/services/embedding", json={"enabled": True, "provider": "ollama", "model": "bge-m3", "base_url": "http://localhost:11434/v1", "dimensions": 1024})
                    self.assertEqual(response.status_code, 200, response.text)
                    response = await client.put("/api/desktop/services/search", json={"enabled": True, "api_key": "search-secret"})
                    self.assertEqual(response.status_code, 200, response.text)
                    response = await client.put("/api/desktop/services/search", json={"enabled": True})
                    self.assertTrue(response.json()["bocha_key_configured"])
                    self.assertEqual(credentials.read("bocha"), "search-secret")
                    self.assertEqual(response.json()["embedding"]["model"], "bge-m3")
                    response = await client.put("/api/desktop/services/embedding", json={"enabled": False, "provider": "ollama", "model": "bge-m3", "base_url": "http://localhost:11434/v1", "dimensions": 1024})
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertTrue(response.json()["bocha_enabled"])
                    self.assertEqual(credentials.read("bocha"), "search-secret")
            finally:
                services.close()
                store.close()

    async def test_builtin_presets_require_only_key_and_keep_native_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProviderStore(Path(directory) / "providers.sqlite")
            credentials = FakeCredentials()
            app = FastAPI()
            app.include_router(router(store, credentials))
            try:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://desktop") as client:
                    presets = (await client.get("/api/desktop/provider-presets")).json()
                    self.assertEqual([p["id"] for p in presets], ["deepseek", "openai", "dashscope"])
                    for preset in presets:
                        response = await client.post(f"/api/desktop/provider-presets/{preset['id']}", json={"api_key": "test-private-value"})
                        self.assertEqual(response.status_code, 200, response.text)
                        self.assertNotIn("test-private-value", response.text)
                        self.assertEqual(response.json()["builtin_provider"], preset["id"])
                        self.assertEqual(store.get(response.json()["id"]).builtin_provider, preset["id"])
                    self.assertEqual((await client.post("/api/desktop/provider-presets/unknown", json={"api_key": "test"})).status_code, 404)
                    self.assertEqual((await client.post("/api/desktop/provider-presets/deepseek", json={})).status_code, 200)
                    identifier = (await client.post("/api/desktop/provider-presets/deepseek", json={"api_key": "old-key"})).json()["id"]
                    await client.put(f"/api/desktop/provider-presets/openai/{identifier}", json={})
                    self.assertIsNone(credentials.read("provider-" + identifier))
            finally:
                store.close()

    async def test_provider_lifecycle_never_returns_secret(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProviderStore(Path(directory) / "providers.sqlite")
            credentials = FakeCredentials()
            app = FastAPI()
            app.include_router(router(store, credentials))
            try:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://desktop") as client:
                    payload = {"name": "Example", "base_url": "https://example.com/v1",
                               "models": [{"model_id": "model"}], "api_key": "test-private-value"}
                    response = await client.post("/api/desktop/providers", json=payload)
                    self.assertEqual(response.status_code, 200)
                    self.assertNotIn("test-private-value", response.text)
                    identifier = response.json()["id"]
                    self.assertTrue(response.json()["key_configured"])
                    del payload["api_key"]
                    response = await client.put(f"/api/desktop/providers/{identifier}", json=payload)
                    self.assertTrue(response.json()["key_configured"])
                    response = await client.get("/api/desktop/providers")
                    self.assertNotIn("test-private-value", response.text)
                    response = await client.put(f"/api/desktop/providers/{identifier}", json={**payload, "clear_key": True})
                    self.assertFalse(response.json()["key_configured"])
                    self.assertEqual((await client.delete(f"/api/desktop/providers/{identifier}")).status_code, 200)
            finally:
                store.close()

    async def test_service_configuration_is_private_and_validation_is_atomic(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProviderStore(Path(directory) / "providers.sqlite")
            services = SettingsStore(Path(directory) / "settings.sqlite")
            credentials = FakeCredentials()
            app = FastAPI()
            app.include_router(router(store, credentials, services))
            try:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://desktop") as client:
                    data = {"bocha_enabled": True, "bocha_key": "test-search-secret",
                            "embedding_enabled": True, "embedding_provider": "ollama", "embedding_model": "bge-m3",
                            "embedding_base_url": "http://localhost:11434/v1", "embedding_dimensions": 1024}
                    response = await client.put("/api/desktop/services", json=data)
                    self.assertEqual(response.status_code, 200)
                    self.assertNotIn("test-search-secret", response.text)
                    self.assertTrue(response.json()["bocha_key_configured"])
                    invalid = {**data, "bocha_key": "replacement", "embedding_dimensions": 0}
                    self.assertEqual((await client.put("/api/desktop/services", json=invalid)).status_code, 422)
                    self.assertEqual(credentials.read("bocha"), "test-search-secret")
                    self.assertEqual((await client.get("/api/desktop/services")).json()["embedding"]["dimensions"], 1024)
                    online_without_key = {**data, "embedding_provider": "openai",
                                          "embedding_base_url": "https://example.com/v1"}
                    self.assertEqual((await client.put("/api/desktop/services", json=online_without_key)).status_code, 422)
                    self.assertEqual((await client.get("/api/desktop/services")).json()["embedding"]["provider"], "ollama")
            finally:
                services.close()
                store.close()
