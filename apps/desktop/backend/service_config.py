"""Desktop service settings, deliberately excluding credential values."""

from dataclasses import dataclass
from urllib.parse import urlsplit


@dataclass(frozen=True)
class EmbeddingSettings:
    enabled: bool = False
    provider: str = ""
    model: str = ""
    base_url: str = ""
    dimensions: int | None = None
    request_dimensions: bool = False


def validate_embedding(settings: EmbeddingSettings) -> EmbeddingSettings:
    if not settings.enabled:
        return settings
    if settings.provider not in {"openai", "dashscope", "ollama", "custom"}:
        raise ValueError("请选择受支持的向量供应商。")
    if not settings.model.strip() or settings.model != settings.model.strip():
        raise ValueError("向量模型不能为空或包含首尾空白。")
    try:
        url = urlsplit(settings.base_url)
        valid_url = (url.scheme in {"http", "https"} and bool(url.hostname)
                     and not url.username and not url.password and not url.query
                     and not url.fragment and url.port != 0)
    except ValueError:
        valid_url = False
    if not valid_url:
        raise ValueError("向量服务地址无效。")
    if url.hostname == "api.deepseek.com":
        raise ValueError("DeepSeek 官方 API 不提供向量接口。")
    if isinstance(settings.dimensions, bool) or not isinstance(settings.dimensions, int) or not 1 <= settings.dimensions <= 8192:
        raise ValueError("向量维度必须是 1 到 8192 的整数。")
    return settings


def index_fingerprint(settings: EmbeddingSettings) -> tuple:
    """Only settings affecting the vector space participate; credentials do not."""
    validate_embedding(settings)
    return (settings.provider, settings.model, settings.base_url.rstrip("/"),
            settings.dimensions, settings.request_dimensions)
