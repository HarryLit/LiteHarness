"""Resolve an interpreter for child commands without mistaking a frozen app for Python."""

import shutil
import sys


def child_python() -> str:
    if not getattr(sys, "frozen", False):
        return sys.executable
    executable = shutil.which("python") or shutil.which("python3")
    if not executable:
        raise RuntimeError("此操作需要单独安装 Python 并将其加入 PATH。")
    return executable
