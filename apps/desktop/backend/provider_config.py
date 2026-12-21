"""Validation for Desktop provider settings; credentials are stored elsewhere."""

from dataclasses import dataclass
from urllib.parse import urlsplit


@dataclass(frozen=True)
class DesktopModel:
    model_id: str
    name: str = ""
    thinking_levels: tuple[str, ...] = ()


@dataclass(frozen=True)
class DesktopProvider:
    name: str
    base_url: str
    models: tuple[DesktopModel, ...]
    auth_mode: str = "bearer"
    builtin_provider: str = ""

    @property
    def default_model(self) -> str:
        return self.models[0].model_id


def validate_provider(provider: DesktopProvider) -> DesktopProvider:
    """Reject invalid settings without inspecting or persisting API credentials."""
    if provider.builtin_provider not in {"", "deepseek", "openai", "dashscope"}:
        raise ValueError("供应商预设无效。")
    if not provider.name.strip():
        raise ValueError("供应商名称不能为空。")
    try:
        url = urlsplit(provider.base_url.strip())
        valid_url = (url.scheme in {"http", "https"} and bool(url.hostname)
                     and not url.username and not url.password
                     and not url.query and not url.fragment and url.port != 0)
    except ValueError:
        valid_url = False
    if not valid_url:
        raise ValueError("Base URL 必须是有效的 HTTP(S) 地址，且不能包含凭据、查询或片段。")
    if provider.auth_mode not in {"bearer", "none"}:
        raise ValueError("暂不支持该认证方式。")
    if not provider.models:
        raise ValueError("至少需要配置一个模型。")
    seen = set()
    for model in provider.models:
        if not model.model_id.strip() or model.model_id != model.model_id.strip():
            raise ValueError("模型 ID 不能为空或包含首尾空白。")
        if model.model_id in seen:
            raise ValueError("同一供应商的模型 ID 不能重复。")
        seen.add(model.model_id)
        levels = model.thinking_levels
        if any(not item.strip() or item != item.strip() for item in levels) or len(set(levels)) != len(levels):
            raise ValueError("思考档位不能为空、重复或包含首尾空白。")
    return provider
