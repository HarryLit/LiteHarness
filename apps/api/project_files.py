"""Reusable, read-only project directory browser and local native-open entry."""

import mimetypes
import codecs
import os
import shutil
import subprocess
import sys
from itertools import islice
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from apps.api.client_environment import is_local_request, require_local

router = APIRouter(prefix="/api/files", tags=["project-files"])


@router.get("/environment")
def environment(request: Request):
    local = is_local_request(request)
    return {"access": "local" if local else "remote", "native_open": local,
            "native_picker": local, "host_label": "此电脑" if local else "服务器"}


def target(request, project_id, root_index, relative=""):
    runtime = request.app.state.runtime
    if runtime.store.project(project_id) is None:
        raise HTTPException(404, "项目不存在。")
    roots = runtime.project_folders(project_id)
    if root_index >= len(roots):
        raise HTTPException(404, "项目文件夹不存在。")
    root = Path(roots[root_index]).resolve()
    try:
        path = (root / relative).resolve()
        if not path.is_relative_to(root):
            raise HTTPException(403, "不能访问项目文件夹之外的位置。")
        if not root.is_dir() or not path.exists():
            raise HTTPException(404, "文件或文件夹已不存在。")
    except (OSError, ValueError):
        raise HTTPException(400, "无法访问此路径。") from None
    return roots, root, path


def open_native(path):
    if sys.platform == "win32":
        os.startfile(str(path))
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif shutil.which("xdg-open"):
        subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        raise OSError("No native file manager")


@router.post("/projects/{project_id}/open")
def open_project(project_id: str, request: Request):
    require_local(request)
    _, _, path = target(request, project_id, 0)
    try:
        open_native(path)
    except OSError:
        raise HTTPException(503, "无法打开资源管理器，请使用网页文件目录。") from None
    return {"opened": True, "path": str(path)}


@router.get("/projects/{project_id}")
def directory(project_id: str, request: Request, root_index: int = Query(0, ge=0), path: str = ""):
    roots, root, folder = target(request, project_id, root_index, path)
    if not folder.is_dir():
        raise HTTPException(400, "请选择文件夹。")
    try:
        with os.scandir(folder) as iterator:
            children = list(islice(iterator, 1001))
        entries = []
        for child in children[:1000]:
            item = Path(child.path)
            try:
                blocked = not item.resolve().is_relative_to(root)
                stat = item.stat() if not blocked else None
                entries.append({"name": child.name, "path": item.relative_to(root).as_posix(),
                    "directory": child.is_dir() if not blocked else False, "blocked": blocked,
                    "size": stat.st_size if stat else None, "modified": stat.st_mtime if stat else None})
            except OSError:
                entries.append({"name": child.name, "path": item.relative_to(root).as_posix(), "directory": False, "blocked": True, "size": None, "modified": None})
        entries.sort(key=lambda row: (not row["directory"], row["name"].casefold()))
        return {"roots": roots, "root_index": root_index, "path": "" if folder == root else folder.relative_to(root).as_posix(),
                "absolute_path": str(folder), "entries": entries, "truncated": len(children) > 1000}
    except OSError:
        raise HTTPException(403, "没有权限读取此文件夹。") from None


@router.get("/projects/{project_id}/content")
def content(project_id: str, request: Request, path: str, root_index: int = Query(0, ge=0)):
    _, _, file = target(request, project_id, root_index, path)
    if not file.is_file():
        raise HTTPException(400, "请选择文件。")
    try:
        with file.open("rb") as stream:
            raw = stream.read(256 * 1024 + 1)
        truncated = len(raw) > 256 * 1024
        raw = raw[:256 * 1024]
        binary = b"\0" in raw
        try:
            text = "" if binary else codecs.getincrementaldecoder("utf-8-sig")(errors="strict").decode(raw, final=not truncated)
        except UnicodeDecodeError:
            text, binary = "", True
        return {"name": file.name, "path": path, "text": text, "binary": binary, "truncated": truncated,
                "size": file.stat().st_size, "mime": mimetypes.guess_type(file.name)[0] or "application/octet-stream"}
    except OSError:
        raise HTTPException(403, "没有权限读取此文件。") from None


@router.get("/projects/{project_id}/download")
def download(project_id: str, request: Request, path: str, root_index: int = Query(0, ge=0)):
    _, _, file = target(request, project_id, root_index, path)
    if not file.is_file():
        raise HTTPException(400, "请选择文件。")
    return FileResponse(file, filename=file.name, media_type="application/octet-stream")
