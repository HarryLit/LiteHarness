"""Shared OpenAI-compatible embeddings for the library and long-term memory."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values
from openai import OpenAI

from liteharness.config import ConfigError


@dataclass(frozen=True)
class EmbeddingProvider:
    base_url: str
    key_env: str
    default_model: str
    model_dimensions: dict[str, int]
    configurable_dimensions: bool = False


PROVIDERS = {
    "openai": EmbeddingProvider("https://api.openai.com/v1", "OPENAI_API_KEY", "text-embedding-3-small",
                                {"text-embedding-3-small": 1536, "text-embedding-3-large": 3072,
                                 "text-embedding-ada-002": 1536}, True),
    "dashscope": EmbeddingProvider("https://dashscope.aliyuncs.com/compatible-mode/v1", "DASHSCOPE_API_KEY",
                                  "text-embedding-v4", {"text-embedding-v4": 1024, "text-embedding-v3": 1024,
                                                        "qwen3.7-text-embedding": 1024,
                                                        "qwen3.7-text-embedding-flash": 1024,
                                                        "text-embedding-v2": 1536, "text-embedding-v1": 1536}, True),
    "ollama": EmbeddingProvider("http://127.0.0.1:11434/v1", "", "bge-m3",
                                {"bge-m3": 1024, "bge-m3:latest": 1024, "qwen3-embedding:0.6b": 1024,
                                 "qwen3-embedding:4b": 2560, "qwen3-embedding:8b": 4096}),
    "custom": EmbeddingProvider("", "", "", {}),
}


@dataclass(frozen=True)
class EmbeddingConfig:
    model: str
    base_url: str
    dimensions: int
    api_key: str = field(repr=False)
    request_dimensions: bool = False

    @classmethod
    def load(cls, env_file: Path):
        env = {**dotenv_values(env_file, encoding="utf-8-sig"), **os.environ}
        provider = (env.get("EMBEDDING_PROVIDER") or "").strip().lower()
        model = (env.get("EMBEDDING_MODEL") or "").strip()
        url = (env.get("EMBEDDING_BASE_URL") or "").strip().rstrip("/")
        key = (env.get("EMBEDDING_API_KEY") or "").strip()
        dims = (env.get("EMBEDDING_DIMS") or "").strip()
        if not any((provider, model, url, key, dims)):
            return None
        provider = provider or "custom"
        if provider == "deepseek":
            raise ConfigError("DeepSeek 官方 API 未提供 Embedding，请选择其他 EMBEDDING_PROVIDER。")
        preset = PROVIDERS.get(provider)
        if preset is None:
            raise ConfigError("EMBEDDING_PROVIDER 可选 openai、dashscope、ollama 或 custom。")

        model = model or preset.default_model
        url = url or preset.base_url
        if not model:
            raise ConfigError("请设置 EMBEDDING_MODEL。")
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
            raise ConfigError("EMBEDDING_BASE_URL 必须是有效的 HTTP(S) API 地址。")
        if parsed.hostname == "api.deepseek.com":
            raise ConfigError("DeepSeek 官方 API 未提供 Embedding，请使用其他向量接口地址。")

        key = key or (env.get(preset.key_env) or "").strip()
        if not key and provider in ("ollama", "custom") and parsed.hostname in ("localhost", "127.0.0.1", "::1"):
            key = "local"
        if not key:
            raise ConfigError(f"请设置 EMBEDDING_API_KEY{f' 或 {preset.key_env}' if preset.key_env else ''}。")
        native_dims = preset.model_dimensions.get(model)
        try:
            dimensions = int(dims) if dims else native_dims
        except ValueError:
            dimensions = None
        if dimensions is None or not 1 <= dimensions <= 8192:
            raise ConfigError("EMBEDDING_DIMS 必须是 1 到 8192 的整数，预设模型可留空。")
        send_dimensions = preset.configurable_dimensions and bool(dims) and dimensions != native_dims
        override = (env.get("EMBEDDING_REQUEST_DIMENSIONS") or "").strip().lower()
        if override:
            if override not in ("true", "false"):
                raise ConfigError("EMBEDDING_REQUEST_DIMENSIONS 必须是 true 或 false。")
            send_dimensions = override == "true"
        return cls(model, url, dimensions, key, send_dimensions)

    def embed(self, texts: list[str], stopped=lambda: False) -> list[list[float]]:
        vectors = []
        options = {"dimensions": self.dimensions} if self.request_dimensions else {}
        with OpenAI(base_url=self.base_url, api_key=self.api_key, timeout=20, max_retries=0) as client:
            for offset in range(0, len(texts), 10):
                if stopped():
                    raise InterruptedError("向量处理已中断。")
                batch = texts[offset:offset + 10]
                response = client.embeddings.create(model=self.model, input=batch, encoding_format="float", **options)
                items = sorted(response.data, key=lambda item: item.index)
                if [item.index for item in items] != list(range(len(batch))) or any(
                    len(item.embedding) != self.dimensions for item in items
                ):
                    raise ValueError("向量服务返回的维度或数量与 EMBEDDING_DIMS 配置不符。")
                vectors.extend(item.embedding for item in items)
        return vectors
