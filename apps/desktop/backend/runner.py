"""Desktop sidecar entry point. No TCP socket is opened here."""

import asyncio
import os
import sys
from pathlib import Path
from dotenv import dotenv_values

from fastapi import FastAPI

from apps.desktop.backend.credentials import CredentialStore
from apps.desktop.backend.provider_store import ProviderStore
from apps.desktop.backend.model_registry import DesktopModelRegistry
from apps.desktop.backend.provider_credentials import provider_key
from apps.desktop.backend.settings_api import router
from apps.desktop.backend.settings_store import SettingsStore
from apps.desktop.backend.service_config import embedding_environment_key
from apps.desktop.backend.stdio import serve
from apps.api.client_environment import DESKTOP_IDENTITY


def _isolate_environment():
    for key in list(os.environ):
        if (key.startswith(("MODEL_", "EMBEDDING_", "LITEHARNESS_REMOTE_"))
                or key in {"BOCHA_API_KEY", "OPENAI_API_KEY", "DASHSCOPE_API_KEY", "DEEPSEEK_API_KEY"}):
            os.environ.pop(key, None)


def _configure_runtime(provider, identifier, services, credentials, environment=None):
    key = provider_key(provider, identifier, credentials, environment or {})
    os.environ.update({"MODEL_NAME": provider.default_model, "MODEL_API_KEY": key or "local",
                       "MODEL_BASE_URL": provider.base_url, "MODEL_THINKING": "auto",
                       "MODEL_PROVIDER": provider.builtin_provider,
                       "MODEL_NO_AUTH": str(provider.auth_mode == "none").lower()})
    search, embedding = services.get()
    if search:
        search_key = credentials.read("bocha")
        if search_key:
            os.environ["BOCHA_API_KEY"] = search_key
    if embedding.enabled:
        os.environ.update({"EMBEDDING_PROVIDER": embedding.provider, "EMBEDDING_MODEL": embedding.model,
                           "EMBEDDING_BASE_URL": embedding.base_url,
                           "EMBEDDING_DIMS": str(embedding.dimensions),
                           "EMBEDDING_REQUEST_DIMENSIONS": str(embedding.request_dimensions).lower()})
        embedding_key = credentials.read("embedding") or embedding_environment_key(embedding.provider, environment or {})
        if embedding_key:
            os.environ["EMBEDDING_API_KEY"] = embedding_key
    return True


async def run(root: Path, reader, writer):
    # Inherit only explicitly supported credentials; other runtime settings remain isolated.
    names = ("DEEPSEEK_API_KEY", "OPENAI_API_KEY", "DASHSCOPE_API_KEY", "EMBEDDING_API_KEY")
    file_values = dotenv_values(root / ".env", encoding="utf-8-sig")
    environment = {name: os.environ.get(name) or file_values.get(name) or "" for name in names}
    _isolate_environment()
    root.mkdir(parents=True, exist_ok=True)
    providers = ProviderStore(root / "desktop-providers.sqlite")
    services = SettingsStore(root / "desktop-settings.sqlite")
    credentials = CredentialStore()
    try:
        providers.ensure_builtins()
        identifiers = providers.list_ids()
        ready = bool(identifiers) and _configure_runtime(providers.get(identifiers[0]), identifiers[0], services, credentials, environment)
        if ready:
            from apps.api.main import create_app
            app = create_app(root)
        else:
            app = FastAPI()
        app.include_router(router(providers, credentials, services, environment))

        @app.get("/api/desktop/status")
        async def status():
            return {"configured": ready}

        async with app.router.lifespan_context(app):
            if ready:
                app.state.runtime.registry = DesktopModelRegistry(providers, credentials, environment)
            await serve(app, reader, writer, DESKTOP_IDENTITY)
    finally:
        services.close()
        providers.close()


def main():
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        raise RuntimeError("LOCALAPPDATA is unavailable")
    protocol_output = sys.stdout.buffer
    # Third-party libraries may print diagnostics; keep stdout exclusive to frames.
    sys.stdout = sys.stderr
    asyncio.run(run(Path(local_app_data) / "LiteHarness", sys.stdin.buffer, protocol_output))


if __name__ == "__main__":
    main()
