"""List filesystem entries under roots exposed for the Web picker."""

import json
import os
from heapq import nsmallest
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from fastapi import APIRouter, HTTPException, Query


def host_file_picker_router(app_root: Path) -> APIRouter:
    router = APIRouter(prefix="/api/host-file-picker", tags=["host-file-picker"])
    settings = dotenv_values(app_root / ".env", encoding="utf-8-sig")
    raw = os.environ.get("HOST_FILE_PICKER_ROOTS", settings.get("HOST_FILE_PICKER_ROOTS"))
    config_error = "HOST_FILE_PICKER_ROOTS 必须是由绝对目录路径组成的 JSON 数组。"
    try:
        configured = json.loads(raw) if raw else []
    except json.JSONDecodeError:
        raise ValueError(config_error) from None
    if not isinstance(configured, list) or any(
        not isinstance(path, str) or not Path(path).expanduser().is_absolute()
        for path in configured
    ):
        raise ValueError(config_error)
    roots = list(dict.fromkeys(
        path.resolve() for path in [app_root / "workspace", *(Path(value).expanduser() for value in configured)]
    ))

    @router.get("/roots")
    def list_roots():
        return [{"id": index, "name": root.name or root.anchor, "path": str(root)}
                for index, root in enumerate(roots) if root.is_dir()]

    @router.get("/directory")
    def list_directory(
        root_id: int = Query(ge=0),
        path: str = Query(default="", max_length=4096),
        mode: Literal["file", "directory"] = "directory",
        query: str = Query(default="", max_length=255),
    ):
        if root_id >= len(roots):
            raise HTTPException(404, "浏览位置不存在。")
        root = roots[root_id]
        relative = Path(path)
        if relative.anchor or ".." in relative.parts:
            raise HTTPException(403, "只能浏览已开放的目录。")
        try:
            folder = (root / relative).resolve(strict=True)
            if not folder.is_relative_to(root):
                raise HTTPException(403, "只能浏览已开放的目录。")
            if not folder.is_dir():
                raise HTTPException(404, "文件夹不存在。")
            with os.scandir(folder) as children:
                entries = nsmallest(
                    501,
                    directory_entries(children, root, mode, query.casefold()),
                    key=lambda item: (item["kind"] != "directory", item["name"].casefold(), item["name"]),
                )
        except (FileNotFoundError, NotADirectoryError):
            raise HTTPException(404, "文件夹不存在。") from None
        except (OSError, RuntimeError, ValueError):
            raise HTTPException(403, "无法浏览此文件夹。") from None
        return {
            "path": "" if folder == root else folder.relative_to(root).as_posix(),
            "absolute_path": str(folder),
            "entries": entries[:500],
            "truncated": len(entries) > 500,
        }

    return router


def directory_entries(children, root: Path, mode: str, query: str):
    for child in children:
        if query not in child.name.casefold():
            continue
        try:
            if child.is_dir():
                kind = "directory"
            elif mode == "file" and child.is_file():
                kind = "file"
            else:
                continue
            path = Path(child.path)
            if not path.resolve(strict=True).is_relative_to(root):
                continue
        except (OSError, RuntimeError, ValueError):
            continue
        yield {"name": child.name, "path": path.relative_to(root).as_posix(),
               "absolute_path": str(path), "kind": kind}
