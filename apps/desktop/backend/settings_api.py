"""Desktop-only configuration API. Mount only behind the private Desktop bridge."""

from dataclasses import asdict
from uuid import uuid4
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from liteharness.provider_adapter import load_providers_config

from .provider_config import DesktopModel, DesktopProvider, validate_provider
from .service_config import EmbeddingSettings, embedding_environment_key, validate_embedding
from .provider_credentials import provider_key


class ModelInput(BaseModel):
    model_id: str = Field(max_length=256)
    name: str = Field(default="", max_length=256)
    thinking_levels: list[str] = Field(default_factory=list, max_length=32)


class ProviderInput(BaseModel):
    name: str = Field(max_length=128)
    base_url: str = Field(max_length=2048)
    auth_mode: str = "bearer"
    models: list[ModelInput] = Field(max_length=100)
    api_key: str | None = Field(default=None, max_length=1280, repr=False)
    clear_key: bool = False


class PresetInput(BaseModel):
    api_key: str | None = Field(default=None, max_length=1280, repr=False)
    clear_key: bool = False


PRESETS = ("deepseek", "openai", "dashscope")


def preset_provider(identifier: str) -> DesktopProvider:
    if identifier not in PRESETS:
        raise HTTPException(404, "供应商预设不存在。")
    definition = load_providers_config()[identifier]
    models = definition["models"]
    default = definition["default_model_name"]
    names = [default, *(name for name in models if name != default)]
    return validate_provider(DesktopProvider(definition.get("name", identifier), definition["base_url"],
        tuple(DesktopModel(name, models[name].get("name", name)) for name in names), "bearer", identifier))


class ServicesInput(BaseModel):
    bocha_enabled: bool = False
    bocha_key: str | None = Field(default=None, max_length=1280, repr=False)
    clear_bocha_key: bool = False
    embedding_enabled: bool = False
    embedding_provider: str = Field(default="", max_length=40)
    embedding_model: str = Field(default="", max_length=256)
    embedding_base_url: str = Field(default="", max_length=2048)
    embedding_dimensions: int | None = None
    embedding_request_dimensions: bool = False
    embedding_key: str | None = Field(default=None, max_length=1280, repr=False)
    clear_embedding_key: bool = False


class SearchInput(BaseModel):
    enabled: bool
    api_key: str | None = Field(default=None, max_length=1280, repr=False)
    clear_key: bool = False


class EmbeddingInput(BaseModel):
    enabled: bool
    provider: str = Field(default="", max_length=40)
    model: str = Field(default="", max_length=256)
    base_url: str = Field(default="", max_length=2048)
    dimensions: int | None = None
    request_dimensions: bool = False
    api_key: str | None = Field(default=None, max_length=1280, repr=False)
    clear_key: bool = False


def router(providers, credentials, services=None, environment=None):
    routes = APIRouter(prefix="/api/desktop")

    def public(identifier, provider):
        return {"id": identifier, **asdict(provider),
                "default_model": provider.default_model,
                "api_key_env": load_providers_config().get(provider.builtin_provider, {}).get("api_key_env") if provider.builtin_provider else None,
                "key_configured": credentials.read("provider-" + identifier) is not None,
                "environment_key_configured": bool(provider_key(provider, identifier, credentials, environment or {})) and not bool(credentials.read("provider-" + identifier))}

    @routes.get("/providers")
    async def list_providers():
        return [public(identifier, providers.get(identifier)) for identifier in providers.list_ids()]

    async def persist(identifier: str, provider: DesktopProvider, api_key: str | None, clear_key: bool):
        if len(identifier) != 32 or any(c not in "0123456789abcdef" for c in identifier):
            raise HTTPException(422, "供应商 ID 无效。")
        if clear_key and api_key is not None:
            raise HTTPException(422, "不能同时设置和清除密钥。")
        try:
            validate_provider(provider)
            target = "provider-" + identifier
            previous = credentials.read(target)
            old_provider = providers.get(identifier)
            if old_provider and old_provider.builtin_provider != provider.builtin_provider and api_key is None:
                clear_key = True
            if api_key is not None:
                if not api_key.strip():
                    raise ValueError("API Key 不能为空。")
                credentials.save(target, api_key.strip())
            elif clear_key:
                credentials.delete(target)
            try:
                providers.save(provider, identifier)
            except Exception:
                if api_key is not None or clear_key:
                    if previous is None:
                        credentials.delete(target)
                    else:
                        credentials.save(target, previous)
                raise
            return public(identifier, provider)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @routes.get("/provider-presets")
    async def list_presets():
        return [{"id": identifier, "name": "DashScope（阿里云百炼）" if identifier == "dashscope" else preset_provider(identifier).name}
                for identifier in PRESETS]

    @routes.put("/provider-presets/{preset}/{identifier}")
    async def save_preset(preset: str, identifier: str, value: PresetInput):
        provider = preset_provider(preset)
        return await persist(identifier, provider, value.api_key, value.clear_key)

    @routes.post("/provider-presets/{preset}")
    async def create_preset(preset: str, value: PresetInput):
        return await save_preset(preset, uuid4().hex, value)

    @routes.put("/providers/{identifier}")
    async def save_provider(identifier: str, value: ProviderInput):
        current = providers.get(identifier)
        if current and current.builtin_provider:
            raise HTTPException(422, "内置供应商不能改为自定义供应商。")
        provider = DesktopProvider(value.name, value.base_url,
                                   tuple(DesktopModel(item.model_id, item.name, tuple(item.thinking_levels)) for item in value.models),
                                   value.auth_mode)
        return await persist(identifier, provider, value.api_key, value.clear_key)

    @routes.post("/providers")
    async def create_provider(value: ProviderInput):
        return await save_provider(uuid4().hex, value)

    @routes.delete("/providers/{identifier}")
    async def delete_provider(identifier: str):
        if len(identifier) != 32 or any(c not in "0123456789abcdef" for c in identifier):
            raise HTTPException(422, "供应商 ID 无效。")
        if providers.get(identifier) is None:
            raise HTTPException(404, "供应商不存在。")
        if providers.get(identifier).builtin_provider:
            raise HTTPException(422, "内置供应商不能删除，可清除已保存的密钥。")
        # If deleting the credential fails, keep the provider and report failure.
        credentials.delete("provider-" + identifier)
        providers.delete(identifier)
        return {"deleted": True}

    @routes.delete("/providers/{identifier}/key")
    async def delete_provider_key(identifier: str):
        provider = providers.get(identifier)
        if provider is None:
            raise HTTPException(404, "供应商不存在。")
        credentials.delete("provider-" + identifier)
        return public(identifier, provider)

    if services is not None:
        def public_services():
            bocha, embedding = services.get()
            return {"bocha_enabled": bocha, "bocha_key_configured": credentials.read("bocha") is not None,
                    "embedding": asdict(embedding), "embedding_key_configured": credentials.read("embedding") is not None,
                    "embedding_environment_keys": [name for name in ("EMBEDDING_API_KEY", "OPENAI_API_KEY", "DASHSCOPE_API_KEY")
                                                   if (environment or {}).get(name, "").strip()]}

        @routes.get("/services")
        async def get_services():
            return public_services()

        @routes.delete("/services/{kind}/key")
        async def delete_service_key(kind: str):
            targets = {"search": "bocha", "embedding": "embedding"}
            if kind not in targets:
                raise HTTPException(404, "服务不存在。")
            credentials.delete(targets[kind])
            return public_services()

        @routes.put("/services")
        async def save_services(value: ServicesInput):
            changes = (("bocha", value.bocha_key, value.clear_bocha_key),
                       ("embedding", value.embedding_key, value.clear_embedding_key))
            if any(secret is not None and clear for _, secret, clear in changes):
                raise HTTPException(422, "不能同时设置和清除密钥。")
            embedding = EmbeddingSettings(value.embedding_enabled, value.embedding_provider, value.embedding_model,
                                          value.embedding_base_url, value.embedding_dimensions,
                                          value.embedding_request_dimensions)
            try:
                validate_embedding(embedding)
                old = {key: credentials.read(key) for key, _, _ in changes}
                effective_key = value.embedding_key if value.embedding_key is not None else (None if value.clear_embedding_key else old["embedding"])
                effective_key = effective_key or embedding_environment_key(embedding.provider, environment or {})
                if embedding.enabled and not effective_key:
                    parsed = urlsplit(embedding.base_url)
                    local_no_key = embedding.provider in {"ollama", "custom"} and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
                    if not local_no_key:
                        raise ValueError("该向量服务需要 API Key。")
                changed = []
                try:
                    for key, secret, clear in changes:
                        if secret is not None:
                            credentials.save(key, secret)
                            changed.append(key)
                        elif clear:
                            credentials.delete(key)
                            changed.append(key)
                    services.save(value.bocha_enabled, embedding)
                except Exception:
                    for key in reversed(changed):
                        if old[key] is None:
                            credentials.delete(key)
                        else:
                            credentials.save(key, old[key])
                    raise
                return public_services()
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc

        @routes.put("/services/search")
        async def save_search(value: SearchInput):
            if value.api_key is not None and value.clear_key:
                raise HTTPException(422, "不能同时设置和清除密钥。")
            _, embedding = services.get()
            old_key = credentials.read("bocha")
            changed = False
            try:
                if value.api_key is not None:
                    credentials.save("bocha", value.api_key)
                    changed = True
                elif value.clear_key:
                    credentials.delete("bocha")
                    changed = True
                services.save(value.enabled, embedding)
            except Exception:
                if changed:
                    if old_key is None:
                        credentials.delete("bocha")
                    else:
                        credentials.save("bocha", old_key)
                raise
            return public_services()

        @routes.put("/services/embedding")
        async def save_embedding(value: EmbeddingInput):
            bocha, _ = services.get()
            return await save_services(ServicesInput(
                bocha_enabled=bocha, embedding_enabled=value.enabled,
                embedding_provider=value.provider, embedding_model=value.model,
                embedding_base_url=value.base_url, embedding_dimensions=value.dimensions,
                embedding_request_dimensions=value.request_dimensions, embedding_key=value.api_key,
                clear_embedding_key=value.clear_key,
            ))

    return routes
