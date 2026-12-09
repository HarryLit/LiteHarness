"""由服务端配置提供模型目录，按选中的提供商解析凭据。"""

import os
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from dotenv import dotenv_values

from liteharness.config import ConfigError, ModelSettings
from liteharness.provider_adapter import (
    build_openai_config,
    load_providers_config,
    resolve_model_settings,
    resolve_thinking_budget,
)


@dataclass(frozen=True)
class ModelChoice:
    provider: str
    model: str
    thinking: str = "auto"


class ModelRegistry:
    def __init__(self, env_file: Path, fallback_model: str):
        self.env_file = env_file
        self.base = resolve_model_settings(env_file)
        self.providers = load_providers_config()
        provider = self.providers.get(self.base.provider, {})
        name = self.base.model_name or provider.get("default_model_name") or fallback_model
        model = provider.get("models", {}).get(name, {})
        thinking = model.get("thinking_aliases", {}).get(self.base.thinking, self.base.thinking)
        if thinking == "auto":
            thinking = model.get("thinking_default", "auto")
        self.default = ModelChoice(self.base.provider, name, thinking)

    def definitions(self, provider: str) -> dict:
        if provider not in self.providers:
            if provider == self.default.provider:
                return {}
            raise ConfigError("提供商不存在，请重新选择。")
        return self.providers[provider]

    def model_definition(self, choice: ModelChoice) -> dict:
        definition = self.definitions(choice.provider)
        model = definition.get("models", {}).get(choice.model)
        if model is None:
            if choice.provider == self.default.provider and choice.model == self.default.model:
                return {"name": choice.model, "vision": None, "thinking": definition.get("thinking", {"default": "auto"})}
            raise ConfigError("模型不在当前提供商的配置列表中。")
        return model

    def settings(self, choice: ModelChoice) -> ModelSettings:
        definition = self.definitions(choice.provider)
        model = self.model_definition(choice)
        if choice.thinking == "auto":
            choice = replace(choice, thinking=model.get("thinking_default", "auto"))
        options = model.get("thinking", definition.get("thinking", {}))
        # 前端仅接收模型的实际选项；CLI 仍兼容 YAML 中的别名映射。
        if (
            choice.thinking != "auto"
            and (choice.thinking == "default" or choice.thinking not in options)
            and resolve_thinking_budget(choice.thinking, model) is None
        ):
            raise ConfigError("所选模型不支持该思考强度，请重新选择。")
        if choice.provider == self.base.provider:
            return replace(self.base, model_name=choice.model, thinking=choice.thinking)
        values = {**dotenv_values(self.env_file, encoding="utf-8-sig"), **os.environ}
        key = (values.get(definition.get("api_key_env", "")) or "").strip()
        # 切换提供商时不用原提供商的通用密钥和地址。
        return ModelSettings(model_name=choice.model, provider=choice.provider, thinking=choice.thinking, api_key=key)

    def catalog(self) -> dict:
        entries = []
        definitions = dict(self.providers)
        if self.default.provider not in definitions:
            definitions[self.default.provider] = {"name": "当前接口配置", "models": {}}
        for identifier, definition in definitions.items():
            models = dict(definition.get("models", {}))
            if identifier == self.default.provider and self.default.model not in models:
                models[self.default.model] = self.model_definition(self.default)
            available = True
            try:
                probe = ModelChoice(identifier, next(iter(models)), "auto")
                build_openai_config(self.settings(probe))
            except ConfigError:
                available = False
            if identifier == self.default.provider:
                # 当前模型已由应用成功创建（包括测试注入与自定义接口）。
                available = True
            entries.append({
                "id": identifier, "name": definition.get("name", identifier),
                "available": available, "key_env": definition.get("api_key_env", "MODEL_API_KEY"),
                "default_model": definition.get("default_model_name", self.default.model),
                "models": [{
                    "id": name, "name": model.get("name", name), "vision": model.get("vision"),
                    "thinking": self.thinking_options(model.get("thinking", definition.get("thinking", {}))),
                    "thinking_default": model.get("thinking_default", "auto"),
                    "thinking_title": model.get("thinking_title", "思考强度"),
                    "thinking_labels": model.get("thinking_labels", {}),
                    "thinking_budget": model.get("thinking_budget"),
                    "thinking_source": model.get("thinking_source"),
                    "thinking_legacy": {
                        key: value for key, value in model.get("thinking_aliases", {}).items()
                        if value.startswith("budget:") or value == "enabled"
                    },
                } for name, model in models.items()],
            })
        return {"providers": entries, "default": asdict(self.default)}

    @staticmethod
    def thinking_options(options: dict) -> list[str]:
        # 只展示实际档位；不提供推理参数的模型保留 auto 作为内部兼容值。
        levels = [*(["none"] if "none" in options else []),
                  *[key for key in options if key not in {"default", "none"}]]
        return levels or ["auto"]
