"""Local capability file management; runtime snapshots change after restart."""
import json
import re
import threading
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from uuid import uuid4

import yaml
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from apps.api.client_environment import is_local_request
from apps.api.remote_operator import is_remote_operator
from liteharness.mcp_client import ServerConfig
from liteharness.skills import parse_skill


def require_capability_operator(request: Request):
    if not (is_local_request(request) or is_remote_operator(request)):
        raise HTTPException(403, "请在本机使用此功能，或先以远程操作员身份登录。")


class SkillValue(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=1024)
    content: str = Field(min_length=1, max_length=32768)
    enabled: bool = True


def router(root: Path):
    routes = APIRouter(prefix="/api/settings")
    lock = threading.RLock()
    skills = root / "skills"
    config_path = root / "mcp.json"

    def skill_path(identifier):
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", identifier):
            raise HTTPException(422, "Skill ID 只能使用小写字母、数字、下划线和短横线。")
        path = skills / identifier
        if path.is_symlink() or not path.resolve().is_relative_to(skills.resolve()):
            raise HTTPException(422, "Skill 路径无效。")
        for name in ("SKILL.md", ".disabled"):
            if (path / name).is_symlink():
                raise HTTPException(422, "不支持编辑链接文件。")
        return path

    def atomic(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
        try:
            temporary.write_text(text, encoding="utf-8")
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

    def read_config():
        try:
            if not config_path.exists():
                return {"servers": {}}
            if config_path.is_symlink() or config_path.stat().st_size > 65536:
                raise ValueError()
            data = json.loads(config_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or set(data) != {"servers"} or not isinstance(data["servers"], dict):
                raise ValueError()
            for identifier, value in data["servers"].items():
                if not re.fullmatch(r"[a-z][a-z0-9_]{0,23}", identifier):
                    raise ValueError()
                ServerConfig.model_validate(value)
            return data
        except (ValueError, OSError):
            raise HTTPException(422, "mcp.json 无效，请先修复本地配置文件。")

    def signature():
        values = []
        if skills.is_dir():
            for directory in sorted(skills.iterdir()):
                if directory.is_dir() and not directory.is_symlink():
                    for name in ("SKILL.md", ".disabled"):
                        path = directory / name
                        if path.is_file() and not path.is_symlink():
                            values.append((str(path), path.stat().st_mtime_ns, path.stat().st_size))
        if config_path.exists():
            values.append((str(config_path), config_path.stat().st_mtime_ns, config_path.stat().st_size))
        return values

    initial = signature()

    @routes.get("/skills")
    def list_skills():
        with lock:
            items = []
            if skills.is_dir():
                for directory in sorted(skills.iterdir())[:50]:
                    if not directory.is_dir() or not (directory / "SKILL.md").exists():
                        continue
                    try:
                        path = skill_path(directory.name)
                        file = path / "SKILL.md"
                        if file.stat().st_size > 32768:
                            raise ValueError()
                        metadata, content = parse_skill(file.read_text(encoding="utf-8-sig"))
                        item = SkillValue(name=metadata["name"], description=metadata["description"], content=content, enabled=not (path / ".disabled").exists())
                        items.append({"id": directory.name, **item.model_dump()})
                    except (HTTPException, OSError, ValueError, TypeError, KeyError, yaml.YAMLError):
                        items.append({"id": directory.name, "error": "文件格式无效或不可读取，请检查本地 SKILL.md。"})
            return {"items": items, "restart_required": signature() != initial}

    @routes.post("/skills/import", dependencies=[Depends(require_capability_operator)])
    def import_skill(paths: str = Form(), files: list[UploadFile] = File()):
        try:
            names = json.loads(paths)
            if not isinstance(names, list) or not 1 <= len(names) == len(files) <= 100:
                raise ValueError()
            entries = {}
            seen = set()
            remaining = 8 * 1024 * 1024
            for name, file in zip(names, files, strict=True):
                if not isinstance(name, str) or len(name) > 240:
                    raise ValueError()
                parts = name.split("/")
                if any(not part or part.casefold() in {".", "..", ".git", ".disabled"}
                       or part.endswith((".", " ")) or PureWindowsPath(part).is_reserved()
                       or re.search(r'[\\:<>|?*"\x00-\x1f]', part) for part in parts):
                    raise ValueError()
                key = name.casefold()
                if key in seen:
                    raise ValueError()
                seen.add(key)
                contents = file.file.read(remaining + 1)
                remaining -= len(contents)
                if remaining < 0:
                    raise HTTPException(413, "Skill 文件总大小不能超过 8 MiB。")
                entries[name] = contents
            if any("/".join(name.split("/")[:i]).casefold() in seen
                   for name in entries for i in range(1, len(name.split("/")))):
                raise ValueError()
        except ValueError:
            raise HTTPException(422, "Skill 文件路径无效、重复，或文件数量超过 100 个。") from None
        document = entries.get("SKILL.md")
        if document is None or len(document) > 32768:
            raise HTTPException(422, "请在文件夹根目录提供不超过 32 KiB 的 SKILL.md。")
        try:
            metadata, _ = parse_skill(document.decode("utf-8-sig"))
            identifier = metadata["name"]
            if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", identifier) or len(identifier) > 64:
                raise ValueError("SKILL.md 的 name 需为小写字母、数字或单个连字符组成的名称（最多 64 字符）。")
        except (UnicodeError, yaml.YAMLError):
            raise HTTPException(422, "SKILL.md 应使用 UTF-8 和有效的 YAML 元数据。") from None
        except ValueError as failure:
            raise HTTPException(422, str(failure)) from None
        with lock:
            path = skill_path(identifier)
            if path.exists():
                raise HTTPException(409, "同名 Skill 目录已存在，请编辑已有 Skill。")
            if skills.exists() and sum(p.is_dir() for p in skills.iterdir()) >= 50:
                raise HTTPException(422, "最多保存 50 个 Skill。")
            skills.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=skills) as staging:
                staged = Path(staging) / identifier
                staged.mkdir()
                for name, contents in entries.items():
                    file = staged / name
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.write_bytes(contents)
                staged.rename(path)
        return {"saved": True, "id": identifier}

    @routes.put("/skills/{identifier}")
    def save_skill(identifier: str, body: SkillValue):
        with lock:
            path = skill_path(identifier)
            if not all(value.strip() for value in (body.name, body.description, body.content)):
                raise HTTPException(422, "名称、说明和内容不能为空。")
            if not path.exists() and skills.exists() and sum(p.is_dir() for p in skills.iterdir()) >= 50:
                raise HTTPException(422, "最多保存 50 个 Skill。")
            metadata = {}
            existing = path / "SKILL.md"
            if existing.is_file() and existing.stat().st_size <= 32768:
                try:
                    metadata, _ = parse_skill(existing.read_text(encoding="utf-8-sig"))
                except (ValueError, OSError, yaml.YAMLError):
                    pass
            metadata.update(name=body.name.strip(), description=body.description.strip())
            text = "---\n" + yaml.safe_dump(metadata, allow_unicode=True, sort_keys=False) + "---\n\n" + body.content.strip() + "\n"
            if len(text.encode("utf-8")) > 32768:
                raise HTTPException(422, "Skill 文件不能超过 32 KiB。")
            atomic(path / "SKILL.md", text)
            marker = path / ".disabled"
            if body.enabled:
                marker.unlink(missing_ok=True)
            else:
                atomic(marker, "")
            return {"saved": True}

    @routes.delete("/skills/{identifier}")
    def delete_skill(identifier: str):
        with lock:
            path = skill_path(identifier)
            (path / "SKILL.md").unlink(missing_ok=True)
            (path / ".disabled").unlink(missing_ok=True)
            if path.is_dir() and not any(path.iterdir()):
                path.rmdir()
            return {"deleted": True}

    @routes.get("/mcp", dependencies=[Depends(require_capability_operator)])
    def list_mcp(request: Request):
        with lock:
            return {**read_config(), "statuses": request.app.state.runtime.mcp.catalog(), "restart_required": signature() != initial}

    @routes.put("/mcp/{identifier}", dependencies=[Depends(require_capability_operator)])
    def save_mcp(identifier: str, body: ServerConfig):
        with lock:
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,23}", identifier):
                raise HTTPException(422, "服务 ID 需以小写字母开头，仅包含小写字母、数字、下划线，最多 24 字符。")
            try:
                body.validate_connection()
            except ValueError as failure:
                raise HTTPException(422, str(failure)) from None
            data = read_config()
            data["servers"][identifier] = body.model_dump(exclude_none=True)
            text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
            if len(data["servers"]) > 8 or len(text.encode("utf-8")) > 65536:
                raise HTTPException(422, "最多 8 个服务，配置总大小不超过 64 KiB。")
            atomic(config_path, text)
            return {"saved": True}

    @routes.delete("/mcp/{identifier}", dependencies=[Depends(require_capability_operator)])
    def delete_mcp(identifier: str):
        with lock:
            data = read_config()
            data["servers"].pop(identifier, None)
            atomic(config_path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
            return {"deleted": True}

    return routes
