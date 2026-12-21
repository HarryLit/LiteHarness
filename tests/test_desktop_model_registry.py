import tempfile
import unittest
import httpx
from pathlib import Path

from apps.api.model_selection import ModelChoice
from apps.desktop.backend.model_registry import DesktopModelRegistry
from apps.desktop.backend.provider_config import DesktopModel, DesktopProvider
from apps.desktop.backend.provider_store import ProviderStore
from liteharness.config import ConfigError
from liteharness.provider_adapter import build_openai_config
from liteharness.model import create_model_from_settings
from apps.desktop.backend.settings_api import preset_provider


class Keys:
    def read(self, identifier):
        return "sample-key"


class DesktopModelRegistryTests(unittest.TestCase):
    def test_no_auth_does_not_send_authorization_header(self):
        observed = []
        def handler(request):
            observed.append(request.headers.get("authorization"))
            return httpx.Response(200, json={"id":"test", "choices":[{"index":0,"message":{"role":"assistant","content":"ok"},"finish_reason":"stop"}]})
        with tempfile.TemporaryDirectory() as directory, httpx.Client(transport=httpx.MockTransport(handler)) as client:
            store = ProviderStore(Path(directory) / "providers.sqlite")
            try:
                identifier = store.save(DesktopProvider("Local", "http://127.0.0.1:11434/v1", (DesktopModel("local"),), "none"))
                registry = DesktopModelRegistry(store, Keys())
                model = create_model_from_settings(registry.settings(registry.default), http_client=client)
                model.invoke("hello")
                self.assertEqual(observed, [None])
            finally:
                store.close()

    def test_builtin_environment_fallback_and_saved_key_precedence(self):
        class Credentials:
            def __init__(self): self.value = None
            def read(self, identifier): return self.value
        with tempfile.TemporaryDirectory() as directory:
            store = ProviderStore(Path(directory) / "providers.sqlite")
            try:
                credentials = Credentials()
                ids = {name: store.save(preset_provider(name)) for name in ("deepseek", "openai", "dashscope")}
                env = {"DEEPSEEK_API_KEY": "deepseek-test", "OPENAI_API_KEY": "openai-test", "DASHSCOPE_API_KEY": "dashscope-test"}
                registry = DesktopModelRegistry(store, credentials, env)
                for name, identifier in ids.items():
                    model = store.get(identifier).default_model
                    choice = ModelChoice("desktop-" + identifier, model)
                    self.assertEqual(registry.settings(choice).api_key, env[{"deepseek":"DEEPSEEK_API_KEY", "openai":"OPENAI_API_KEY", "dashscope":"DASHSCOPE_API_KEY"}[name]])
                    credentials.value = "saved-test"
                    self.assertEqual(registry.settings(choice).api_key, "saved-test")
                    credentials.value = None
                missing = DesktopModelRegistry(store, credentials, {})
                with self.assertRaises(ConfigError):
                    missing.settings(ModelChoice("desktop-" + ids["openai"], store.get(ids["openai"]).default_model))
            finally:
                store.close()

    def test_builtins_use_native_provider_adapters(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProviderStore(Path(directory) / "providers.sqlite")
            try:
                ids = {name: store.save(preset_provider(name)) for name in ("deepseek", "openai", "dashscope")}
                registry = DesktopModelRegistry(store, Keys())
                for name, identifier in ids.items():
                    provider = store.get(identifier)
                    settings = registry.settings(ModelChoice("desktop-" + identifier, provider.default_model))
                    self.assertEqual(settings.provider, name)
                    self.assertEqual(build_openai_config(settings)["base_url"], provider.base_url)
                    catalog = next(p for p in registry.catalog()["providers"] if p["id"] == "desktop-" + identifier)
                    self.assertEqual(catalog["default_model"], provider.default_model)
                    self.assertGreater(len(catalog["models"]), 1)
                deepseek = store.get(ids["deepseek"])
                choice = ModelChoice("desktop-" + ids["deepseek"], deepseek.default_model, "none")
                self.assertEqual(build_openai_config(registry.settings(choice))["extra_body"]["thinking"]["type"], "disabled")
            finally:
                store.close()

    def test_custom_provider_models_and_thinking_mapping(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProviderStore(Path(directory) / "providers.sqlite")
            identifier = store.save(DesktopProvider("Example", "https://example.com/v1", (
                DesktopModel("one", thinking_levels=("low", "high")), DesktopModel("two"))))
            registry = DesktopModelRegistry(store, Keys())
            store.close()
            self.assertEqual(registry.default.model, "one")
            choice = ModelChoice("desktop-" + identifier, "one", "high")
            result = build_openai_config(registry.settings(choice))
            self.assertEqual(result["reasoning_effort"], "high")
            self.assertEqual(result["base_url"], "https://example.com/v1")
            self.assertEqual(len(registry.catalog()["providers"][0]["models"]), 2)
            with self.assertRaises(ConfigError):
                registry.settings(ModelChoice(choice.provider, "one", "unsupported"))
