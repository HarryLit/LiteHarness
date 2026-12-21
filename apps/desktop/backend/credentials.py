"""Windows Credential Manager adapter used only by Desktop mode."""

import re


class CredentialStore:
    def __init__(self, backend=None):
        if backend is None:
            try:
                import win32cred as backend
            except ImportError as exc:
                raise RuntimeError("Windows 凭据存储不可用，请检查 Desktop 安装。") from exc
        self._backend = backend

    @staticmethod
    def _target(identifier: str) -> str:
        if not re.fullmatch(r"(?:bocha|embedding|provider-[0-9a-f]{32})", identifier):
            raise ValueError("凭据标识无效。")
        return f"LiteHarness/Desktop/{identifier}"

    def save(self, identifier: str, secret: str):
        if not secret or len(secret.encode("utf-16-le")) > 2560:
            raise ValueError("凭据不能为空或过长。")
        self._backend.CredWrite({
            "Type": self._backend.CRED_TYPE_GENERIC,
            "TargetName": self._target(identifier),
            "CredentialBlob": secret,
            "Persist": self._backend.CRED_PERSIST_LOCAL_MACHINE,
            "UserName": "LiteHarness",
        }, 0)

    def read(self, identifier: str) -> str | None:
        try:
            item = self._backend.CredRead(self._target(identifier), self._backend.CRED_TYPE_GENERIC, 0)
        except Exception as exc:
            if getattr(exc, "winerror", None) == 1168:
                return None
            raise
        blob = item["CredentialBlob"]
        return blob.decode("utf-16-le") if isinstance(blob, bytes) else blob

    def delete(self, identifier: str) -> bool:
        try:
            self._backend.CredDelete(self._target(identifier), self._backend.CRED_TYPE_GENERIC, 0)
        except Exception as exc:
            if getattr(exc, "winerror", None) == 1168:
                return False
            raise
        return True
