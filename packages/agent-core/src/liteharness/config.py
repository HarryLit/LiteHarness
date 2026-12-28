import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values


DEFAULT_AGENT_MAX_STEPS = 200


class ConfigError(ValueError):
    """模型配置不完整或无效。"""


@dataclass(frozen=True)
class ModelSettings:
    model_name: str
    api_key: str = field(repr=False)
    provider: str = ""
    base_url: str | None = None
    thinking: str = "auto"
    thinking_parameters: dict | None = None
    no_auth: bool = False


def load_bocha_api_key(env_file: Path) -> str:
    configured = os.getenv("BOCHA_API_KEY", "").strip()
    if configured:
        return configured
    return (dotenv_values(env_file, encoding="utf-8-sig").get("BOCHA_API_KEY") or "").strip()


def load_api_log_sse(env_file: Path) -> bool:
    value = dotenv_values(env_file, encoding="utf-8-sig").get("API_LOG_SSE")
    return (value or "").strip().lower() == "true"


def load_model_max_concurrent_requests(env_file: Path) -> int:
    settings = {**dotenv_values(env_file, encoding="utf-8-sig"), **os.environ}
    value = (settings.get("MODEL_MAX_CONCURRENT_REQUESTS") or "4").strip() or "4"
    try:
        limit = int(value)
        if limit < 1:
            raise ValueError()
    except ValueError:
        raise ConfigError("MODEL_MAX_CONCURRENT_REQUESTS 必须为正整数。") from None
    return limit


def load_model_settings(env_file: Path = Path(".env")) -> ModelSettings:
    file_settings = dotenv_values(env_file, encoding="utf-8-sig")
    settings = {**file_settings, **os.environ}
    api_key = (file_settings.get("MODEL_API_KEY") or "").strip()
    api_key = api_key or os.getenv("MODEL_API_KEY", "").strip()
    thinking = (settings.get("MODEL_THINKING") or "auto").strip().lower() or "auto"

    return ModelSettings(
        model_name=(settings.get("MODEL_NAME") or "").strip(),
        api_key=api_key,
        provider=(settings.get("MODEL_PROVIDER") or "").strip().lower(),
        base_url=(settings.get("MODEL_BASE_URL") or "").strip() or None,
        thinking=thinking,
        no_auth=(settings.get("MODEL_NO_AUTH") or "").strip().lower() == "true",
    )
