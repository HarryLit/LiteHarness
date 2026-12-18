"""Authenticate remote operators before granting host tool permissions."""

import base64
import binascii
import hmac
import os
from pathlib import Path

from dotenv import dotenv_values
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from apps.api.client_environment import is_local_request


def install_remote_operator_auth(app: FastAPI, root: Path) -> None:
    settings = dotenv_values(root / ".env", encoding="utf-8-sig")
    password = os.environ.get("LITEHARNESS_REMOTE_PASSWORD", settings.get("LITEHARNESS_REMOTE_PASSWORD"))
    test_mode = os.environ.get(
        "LITEHARNESS_REMOTE_APPROVAL_TEST_MODE", settings.get("LITEHARNESS_REMOTE_APPROVAL_TEST_MODE") or ""
    ).strip() == "1"
    if not password and not test_mode:
        return
    expected = f"operator:{password}".encode()

    @app.middleware("http")
    async def authenticate(request: Request, call_next):
        if is_local_request(request):
            return await call_next(request)
        if request.headers.get("sec-fetch-site") == "cross-site" and request.method not in {"GET", "HEAD"}:
            return JSONResponse({"detail": "不能从其他网站提交远程操作。"}, status_code=403)
        if test_mode:
            request.state.remote_approval_test = True
            return await call_next(request)
        if request.url.scheme != "https":
            return JSONResponse({"detail": "远程操作员登录需要 HTTPS。"}, status_code=403)
        scheme, _, value = request.headers.get("authorization", "").partition(" ")
        try:
            credentials = base64.b64decode(value, validate=True) if scheme.lower() == "basic" else b""
        except (ValueError, binascii.Error):
            credentials = b""
        if not hmac.compare_digest(credentials, expected):
            return JSONResponse({"detail": "请以远程操作员身份登录。"}, status_code=401,
                                headers={"WWW-Authenticate": 'Basic realm="LiteHarness", charset="UTF-8"'})
        request.state.remote_operator = True
        return await call_next(request)


def is_remote_operator(request: Request) -> bool:
    return getattr(request.state, "remote_operator", False)


def can_approve_remotely(request: Request) -> bool:
    return is_remote_operator(request) or getattr(request.state, "remote_approval_test", False)
