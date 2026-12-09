"""Local capability file management; runtime snapshots change after restart."""
import json
import re
import threading
from pathlib import Path
from uuid import uuid4

import yaml
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from liteharness.mcp_client import ServerConfig


class SkillValue(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=300)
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
                        text = file.read_text(encoding="utf-8")
                        parts = re.split(r"(?m)^---[ \t]*\r?$", text, maxsplit=2)
                        if len(parts) != 3 or parts[0].strip():
                            raise ValueError()
                        metadata = yaml.safe_load(parts[1])
                        item = SkillValue(name=metadata["name"], description=metadata["description"], content=parts[2].strip(), enabled=not (path / ".disabled").exists())
                        items.append({"id": directory.name, **item.model_dump()})
                    except (HTTPException, OSError, ValueError, TypeError, KeyError, yaml.YAMLError):
                        items.append({"id": directory.name, "error": "文件格式无效或不可读取，请检查本地 SKILL.md。"})
            return {"items": items, "restart_required": signature() != initial}

    @routes.put("/skills/{identifier}")
    def save_skill(identifier: str, body: SkillValue):
        with lock:
            path = skill_path(identifier)
            if not all(value.strip() for value in (body.name, body.description, body.content)):
                raise HTTPException(422, "名称、说明和内容不能为空。")
            if not path.exists() and skills.exists() and sum(p.is_dir() for p in skills.iterdir()) >= 50:
                raise HTTPException(422, "最多保存 50 个 Skill。")
            text = "---\n" + yaml.safe_dump({"name": body.name.strip(), "description": body.description.strip()}, allow_unicode=True, sort_keys=False) + "---\n\n" + body.content.strip() + "\n"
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

    @routes.get("/mcp")
    def list_mcp(request: Request):
        with lock:
            return {**read_config(), "statuses": request.app.state.runtime.mcp.catalog(), "restart_required": signature() != initial}

    @routes.put("/mcp/{identifier}")
    def save_mcp(identifier: str, body: ServerConfig):
        with lock:
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,23}", identifier):
                raise HTTPException(422, "服务 ID 需以小写字母开头，仅包含小写字母、数字、下划线，最多 24 字符。")
            if not body.command.strip() or len(body.args) > 100:
                raise HTTPException(422, "请填写启动命令，参数最多 100 项。")
            data = read_config()
            data["servers"][identifier] = body.model_dump()
            text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
            if len(data["servers"]) > 8 or len(text.encode("utf-8")) > 65536:
                raise HTTPException(422, "最多 8 个服务，配置总大小不超过 64 KiB。")
            atomic(config_path, text)
            return {"saved": True}

    @routes.delete("/mcp/{identifier}")
    def delete_mcp(identifier: str):
        with lock:
            data = read_config()
            data["servers"].pop(identifier, None)
            atomic(config_path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
            return {"deleted": True}

    return routes
