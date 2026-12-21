"""本机目录选择器，供项目等功能复用；独立进程避免 GUI 主线程限制。"""
import json
import subprocess
import sys
import threading
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from apps.api.client_environment import require_local

router = APIRouter(prefix="/api/folders", tags=["folders"])
_lock = threading.Lock()


def validate_folders(values: list[str]) -> list[str]:
    if len(values) > 20:
        raise ValueError("最多绑定 20 个文件夹。")
    result = []
    for value in values:
        path = Path(value).expanduser()
        if not path.is_absolute() or not path.is_dir():
            raise ValueError(f"请选择存在的本地文件夹（绝对路径）：{value}")
        resolved = str(path.resolve())
        if resolved not in result:
            result.append(resolved)
    return result


@router.post("/pick")
def pick_folder(request: Request):
    require_local(request)
    if not _lock.acquire(blocking=False):
        raise HTTPException(409, "已有文件夹选择窗口打开，请先完成选择。")
    try:
        script = """
import json, tkinter as tk
from tkinter import filedialog
root = tk.Tk()
root.withdraw()
root.attributes('-topmost', True)
try:
    value = filedialog.askdirectory(title='选择项目文件夹', parent=root, mustexist=True)
    print(json.dumps({'path': value or None}))
finally:
    root.destroy()
"""
        command = ([sys.executable, "--native-folder-picker"] if sys.platform == "win32" and getattr(sys, "frozen", False)
                   else [sys.executable, "-m", "apps.api.native_folder_picker"] if sys.platform == "win32"
                   else [sys.executable, "-c", script])
        result = subprocess.run(command, capture_output=True,
                                text=True, encoding="utf-8", timeout=300,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            raise HTTPException(503, "本机目录选择器不可用，请手动输入文件夹绝对路径。")
        value = json.loads(result.stdout)
        if value["path"]:
            value["path"] = validate_folders([value["path"]])[0]
        return value
    except subprocess.TimeoutExpired:
        raise HTTPException(408, "选择文件夹超时，请重新打开。")
    finally:
        _lock.release()
