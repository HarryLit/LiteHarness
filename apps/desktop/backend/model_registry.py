"""Desktop model catalogue backed by the Desktop provider store."""

from dataclasses import asdict

from apps.api.model_selection import ModelChoice, ModelRegistry
from liteharness.config import ConfigError, ModelSettings
from liteharness.provider_adapter import load_providers_config, resolve_thinking_budget
from .provider_credentials import provider_key


class DesktopModelRegistry:
    def __init__(self, providers, credentials, environment=None):
        self.credentials = credentials
        self.environment = environment or {}
        self.builtins = load_providers_config()
        ids = providers.list_ids()
        if not ids:
            raise ConfigError("请先配置模型供应商。")
        self.providers = {identifier: providers.get(identifier) for identifier in ids}
        first = self.providers[ids[0]]
        self.default = ModelChoice("desktop-" + ids[0], first.default_model, "auto")

    def _resolve(self, choice):
        if not choice.provider.startswith("desktop-"):
            raise ConfigError("供应商不存在，请重新选择。")
        identifier = choice.provider.removeprefix("desktop-")
        provider = self.providers.get(identifier)
        if provider is None:
            raise ConfigError("供应商不存在，请重新选择。")
        model = next((item for item in provider.models if item.model_id == choice.model), None)
        if model is None:
            raise ConfigError("模型不在当前提供商的配置列表中。")
        if provider.builtin_provider:
            definition = self.builtins[provider.builtin_provider]
            builtin_model = definition["models"].get(choice.model)
            if builtin_model is None:
                raise ConfigError("模型不在当前提供商的配置列表中。")
            options = builtin_model.get("thinking", definition.get("thinking", {}))
            if (choice.thinking != "auto" and (choice.thinking == "default" or choice.thinking not in options)
                    and resolve_thinking_budget(choice.thinking, builtin_model) is None):
                raise ConfigError("所选模型不支持该思考强度。")
        elif choice.thinking != "auto" and choice.thinking not in model.thinking_levels:
            raise ConfigError("所选模型不支持该思考强度。")
        return identifier, provider, model

    def model_definition(self, choice):
        _, provider, model = self._resolve(choice)
        if provider.builtin_provider:
            return self.builtins[provider.builtin_provider]["models"][choice.model]
        return {"name": model.name or model.model_id, "vision": None, "thinking": {}}

    def settings(self, choice):
        identifier, provider, model = self._resolve(choice)
        key = provider_key(provider, identifier, self.credentials, self.environment)
        if provider.auth_mode == "bearer" and not key:
            raise ConfigError("请配置供应商 API Key。")
        if provider.builtin_provider:
            definition = self.model_definition(choice)
            thinking = definition.get("thinking_default", "auto") if choice.thinking == "auto" else choice.thinking
            return ModelSettings(model.model_id, key, provider=provider.builtin_provider, thinking=thinking)
        parameters = None if choice.thinking == "auto" else {"reasoning_effort": choice.thinking}
        return ModelSettings(model.model_id, key or "local", base_url=provider.base_url,
                             thinking_parameters=parameters, no_auth=provider.auth_mode == "none")

    def catalog(self):
        entries = []
        for identifier in self.providers:
            provider = self.providers.get(identifier)
            key = provider_key(provider, identifier, self.credentials, self.environment)
            if provider.builtin_provider:
                definition = self.builtins[provider.builtin_provider]
                models = definition["models"]
                entries.append({"id": "desktop-" + identifier, "name": provider.name, "available": bool(key),
                    "key_env": "", "default_model": provider.default_model,
                    "models": [{"id": item.model_id, "name": models[item.model_id].get("name", item.model_id),
                        "vision": models[item.model_id].get("vision"),
                        "thinking": ModelRegistry.thinking_options(models[item.model_id].get("thinking", definition.get("thinking", {}))),
                        "thinking_default": models[item.model_id].get("thinking_default", "auto"),
                        "thinking_title": models[item.model_id].get("thinking_title", "思考强度"),
                        "thinking_labels": models[item.model_id].get("thinking_labels", {}),
                        "thinking_budget": models[item.model_id].get("thinking_budget"),
                        "thinking_source": models[item.model_id].get("thinking_source"),
                        "thinking_legacy": {k: v for k, v in models[item.model_id].get("thinking_aliases", {}).items()
                                            if v.startswith("budget:") or v == "enabled"}}
                        for item in provider.models if item.model_id in models]})
                continue
            entries.append({"id": "desktop-" + identifier, "name": provider.name,
                            "available": provider.auth_mode == "none" or bool(key), "key_env": "",
                            "default_model": provider.default_model,
                            "models": [{"id": item.model_id, "name": item.name or item.model_id,
                                        "vision": None, "thinking": list(item.thinking_levels) or ["auto"],
                                        "thinking_default": "auto", "thinking_title": "思考强度",
                                        "thinking_labels": {}, "thinking_budget": None,
                                        "thinking_source": None, "thinking_legacy": {}}
                                       for item in provider.models]})
        return {"providers": entries, "default": asdict(self.default)}
