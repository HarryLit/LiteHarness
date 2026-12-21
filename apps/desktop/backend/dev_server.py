"""Local-only browser development adapter for the Desktop application.

Run as a separate process: this module changes model environment variables just
like the Desktop sidecar. It is deliberately not mounted by the normal Web API.
"""

import os
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi.responses import JSONResponse

from apps.api.client_environment import DESKTOP_IDENTITY, is_loopback_peer
from apps.desktop.backend.model_registry import DesktopModelRegistry
from apps.desktop.backend.credentials import CredentialStore
from apps.desktop.backend.provider_store import ProviderStore
from apps.desktop.backend.runner import _configure_runtime, _isolate_environment
from apps.desktop.backend.settings_api import router
from apps.desktop.backend.settings_store import SettingsStore


class DevCredentials:
    """Development credentials use a separate Windows Credential Manager namespace."""

    class WindowsStore(CredentialStore):
        @staticmethod
        def _target(identifier):
            return CredentialStore._target(identifier).replace("LiteHarness/Desktop/", "LiteHarness/DesktopDev/", 1)

    def __init__(self, backend=None):
        self.store = self.WindowsStore(backend) if os.name == "nt" or backend is not None else None
        self.values = {} if self.store is None else None

    def read(self, identifier):
        if self.store is not None:
            return self.store.read(identifier)
        return self.values.get(identifier)

    def save(self, identifier, value):
        if self.store is not None:
            return self.store.save(identifier, value)
        if not value or len(value.encode("utf-16-le")) > 2560:
            raise ValueError("凭据不能为空或过长。")
        self.values[identifier] = value

    def delete(self, identifier):
        if self.store is not None:
            return self.store.delete(identifier)
        return self.values.pop(identifier, None) is not None


def create_dev_app(root: Path):
    names = ("DEEPSEEK_API_KEY", "OPENAI_API_KEY", "DASHSCOPE_API_KEY", "EMBEDDING_API_KEY")
    environment = {name: os.environ.get(name, "") for name in names}
    _isolate_environment()
    providers = ProviderStore(root / "desktop-providers.sqlite")
    services = SettingsStore(root / "desktop-settings.sqlite")
    credentials = DevCredentials()
    providers.ensure_builtins()
    first = providers.list_ids()[0]
    _configure_runtime(providers.get(first), first, services, credentials, environment)

    from apps.api.main import create_app

    app = create_app(root)
    app.include_router(router(providers, credentials, services, environment))

    @app.get("/api/desktop/status")
    async def status():
        return {"configured": True}

    original_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application):
        try:
            async with original_lifespan(application):
                application.state.runtime.registry = DesktopModelRegistry(providers, credentials, environment)
                yield
        finally:
            services.close()
            providers.close()

    app.router.lifespan_context = lifespan

    @app.middleware("http")
    async def local_desktop_only(request, call_next):
        host = request.headers.get("host", "")
        origin = request.headers.get("origin")
        if (not request.client or not is_loopback_peer(request.client.host)
                or host not in {"127.0.0.1:8002", "localhost:8002"}
                or request.headers.get("sec-fetch-site") == "cross-site"
                or (origin and (urlsplit(origin).scheme != "http" or
                                urlsplit(origin).netloc not in {"127.0.0.1:5173", "localhost:5173"}))):
            return JSONResponse({"detail": "Desktop 开发服务只允许本机访问。"}, status_code=403)
        request.scope["liteharness.desktop_identity"] = DESKTOP_IDENTITY
        return await call_next(request)

    return app


def main():
    import uvicorn

    root = Path(__file__).resolve().parents[3] / ".desktop-dev"
    uvicorn.run(create_dev_app(root), host="127.0.0.1", port=8002, proxy_headers=False)


if __name__ == "__main__":
    main()
