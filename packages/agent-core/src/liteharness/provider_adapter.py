import os
import re
from dataclasses import replace
from pathlib import Path
from typing import NotRequired, TypedDict

import yaml
from dotenv import dotenv_values

from liteharness.config import ConfigError, ModelSettings, load_model_settings


PROVIDERS_FILE = Path(__file__).with_name("providers.yaml")


def resolve_model_settings(env_file: Path) -> ModelSettings:
    settings = load_model_settings(env_file)
    if not settings.api_key and settings.provider:
        provider = load_provider_config(settings.provider)
        values = {**dotenv_values(env_file, encoding="utf-8-sig"), **os.environ}
        key = (values.get(provider.get("api_key_env", "")) or "").strip()
        settings = replace(settings, api_key=key)
    return settings


class OpenAICompatibleConfig(TypedDict):
    model: str
    api_key: str
    base_url: str | None
    extra_body: NotRequired[dict[str, object]]
    reasoning_effort: NotRequired[str]
    use_responses_api: NotRequired[bool]


def build_openai_config(settings: ModelSettings) -> OpenAICompatibleConfig:
    """将应用的模型设置转换成 ChatOpenAI 的连接参数。"""
    model_name = settings.model_name
    base_url = settings.base_url
    api_key = settings.api_key
    extra_body = None
    provider_config = {}

    if settings.provider:
        provider_config = load_provider_config(settings.provider)
        extra_body = provider_config.get("extra_body")
        if extra_body is not None and not isinstance(extra_body, dict):
            raise ConfigError(f"providers.yaml 中的 {settings.provider}.extra_body 必须是键值对象。")
        if not api_key:
            api_key_env = provider_config.get("api_key_env")
            if isinstance(api_key_env, str) and api_key_env.strip():
                api_key_env = api_key_env.strip()
                api_key = os.getenv(api_key_env, "").strip()
                if not api_key:
                    raise ConfigError(f"请填写 MODEL_API_KEY，或设置环境变量 {api_key_env}。")

        default_url = provider_config.get("base_url")
        if base_url is None:
            if not isinstance(default_url, str) or not default_url.strip():
                raise ConfigError(f"请在 providers.yaml 中填写 {settings.provider} 的 base_url。")
            base_url = default_url.strip()

        if not model_name:
            default_model_name = provider_config.get("default_model_name")
            if not isinstance(default_model_name, str) or not default_model_name.strip():
                raise ConfigError(
                    f"请在 providers.yaml 中填写 {settings.provider} 的 default_model_name，"
                    "或在 .env 中指定 MODEL_NAME。"
                )
            model_name = default_model_name.strip()

    if not api_key:
        if not settings.provider:
            raise ConfigError(
                "请设置 MODEL_PROVIDER 以读取服务商的密钥环境变量，"
                "或直接填写 MODEL_API_KEY。"
            )
        raise ConfigError("请在 .env 中填写 MODEL_API_KEY，或设置同名环境变量。")
    if not model_name:
        raise ConfigError("请在 .env 中填写 MODEL_NAME，或设置 MODEL_PROVIDER 以使用默认模型。")

    config: OpenAICompatibleConfig = {
        "model": model_name,
        "api_key": api_key,
        "base_url": base_url,
    }
    if extra_body is not None:
        config["extra_body"] = extra_body
    model_config = provider_config.get("models", {}).get(model_name, {})
    if model_config:
        provider_config = {**provider_config, **model_config}
        if model_config.get("api") == "responses":
            config["use_responses_api"] = True
    apply_thinking_config(config, settings, provider_config)
    if settings.thinking_parameters is not None:
        parameters = settings.thinking_parameters
        if set(parameters) - {"reasoning_effort", "extra_body"}:
            raise ConfigError("自定义思考参数无效。")
        if "reasoning_effort" in parameters:
            effort = parameters["reasoning_effort"]
            if not isinstance(effort, str) or not effort.strip():
                raise ConfigError("自定义思考强度无效。")
            config["reasoning_effort"] = effort
        if "extra_body" in parameters:
            body = parameters["extra_body"]
            if not isinstance(body, dict):
                raise ConfigError("自定义思考参数必须是对象。")
            config["extra_body"] = {**config.get("extra_body", {}), **body}
    return config


def apply_thinking_config(
    config: OpenAICompatibleConfig,
    settings: ModelSettings,
    provider_config: dict[str, object],
) -> None:
    """按 YAML 将统一思考强度转换为服务商的请求参数。"""
    mode = settings.thinking.strip().lower() or "auto"
    thinking = provider_config.get("thinking", {})
    if not isinstance(thinking, dict):
        raise ConfigError("providers.yaml 中的 thinking 必须是键值对象。")
    if mode == "auto":
        mode = thinking.get("default", "auto")
    mode = provider_config.get("thinking_aliases", {}).get(mode, mode)
    if mode == "auto":
        return
    if not isinstance(mode, str):
        raise ConfigError("providers.yaml 中 thinking.default 必须是字符串。")
    budget = resolve_thinking_budget(mode, provider_config)
    if budget is not None:
        config["extra_body"] = {**config.get("extra_body", {}), "enable_thinking": True, "thinking_budget": budget}
        return
    parameters = thinking.get(mode)
    if not isinstance(parameters, dict) or not parameters:
        supported = "、".join(str(name) for name in thinking if name != "default")
        raise ConfigError(
            f"MODEL_THINKING 在服务商 {settings.provider or '自定义接口'} 中没有对应的参数映射。"
            f"可选值为 {supported or '（需先在 providers.yaml 中配置）'}，留空或 auto 使用默认配置。"
        )
    if set(parameters) - {"extra_body", "reasoning_effort"}:
        raise ConfigError("thinking 参数映射仅支持 extra_body 和 reasoning_effort。")
    if "reasoning_effort" in parameters:
        effort = parameters["reasoning_effort"]
        if not isinstance(effort, str) or not effort.strip():
            raise ConfigError("thinking.reasoning_effort 必须是非空字符串。")
        config["reasoning_effort"] = effort
    if "extra_body" in parameters:
        body = parameters["extra_body"]
        if not isinstance(body, dict):
            raise ConfigError("thinking.extra_body 必须是键值对象。")
        config["extra_body"] = {**config.get("extra_body", {}), **body}


def resolve_thinking_budget(mode: str, model: dict) -> int | None:
    if not mode.startswith("budget:"):
        return None
    limits = model.get("thinking_budget")
    if limits is None:
        raise ConfigError("所选模型不支持 thinking_budget。")
    minimum, maximum = limits["min"], limits.get("max")
    value = mode.removeprefix("budget:")
    if re.fullmatch(r"[0-9]{1,15}", value):
        budget = int(value)
        if budget >= minimum and (maximum is None or budget <= maximum):
            return budget
    bounds = f"{minimum}～{maximum}" if maximum is not None else f"不小于 {minimum}"
    raise ConfigError(f"thinking_budget 必须是{bounds}的整数。")


def load_providers_config() -> dict[str, dict]:
    try:
        with PROVIDERS_FILE.open(encoding="utf-8-sig") as file:
            config = yaml.safe_load(file)
    except (OSError, UnicodeError, yaml.YAMLError) as error:
        raise ConfigError("无法读取 providers.yaml，请检查文件及其格式。") from error

    providers = config.get("providers") if isinstance(config, dict) else None
    if not isinstance(providers, dict) or not providers:
        raise ConfigError("请在 providers.yaml 的 providers 中配置服务商。")
    if not all(isinstance(name, str) for name in providers):
        raise ConfigError("providers.yaml 中的服务商名称必须是字符串。")
    return providers


def load_provider_config(provider: str) -> dict[str, object]:
    providers = load_providers_config()
    if provider not in providers:
        supported = "、".join(sorted(providers))
        raise ConfigError(f"MODEL_PROVIDER 不受支持，可选值为 {supported}。自定义接口可留空。")

    provider_config = providers[provider]
    if not isinstance(provider_config, dict):
        raise ConfigError(f"providers.yaml 中的 {provider} 必须使用键值配置。")
    return provider_config
