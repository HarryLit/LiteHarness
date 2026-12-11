"""Shared slash-command catalog and explicit Markdown template expansion."""

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)
COMMAND = re.compile(r"^/([a-zA-Z][a-zA-Z0-9-]*)(?:[ \t]+([\s\S]*))?$")
NAME = re.compile(r"[a-z][a-z0-9-]{0,47}")
PARAMETER = re.compile(r"[a-z][a-z0-9_]{0,31}")
PLACEHOLDER = re.compile(r"\{\{\s*([a-z][a-z0-9_]*)\s*\}\}")


@dataclass(frozen=True)
class Command:
    name: str
    description: str
    entries: tuple[str, ...] = ("cli", "web")
    parameters: tuple[str, ...] = ()
    template: str = ""

    def public(self):
        usage = "/" + self.name
        if self.parameters:
            usage += " " + json.dumps(dict.fromkeys(self.parameters, "…"), ensure_ascii=False)
        return {"name": self.name, "description": self.description, "usage": usage}


BUILTINS = (
    Command("help", "查看可用命令"),
    Command("new", "在当前项目新建对话"),
    Command("context", "查看上下文用量"),
    Command("compact", "压缩上下文并应用摘要"),
    Command("memories", "查看长期记忆", ("cli",)),
    Command("exit", "退出命令行", ("cli",)),
)


class CommandCatalog:
    def __init__(self, directory: Path):
        self.commands = {command.name: command for command in BUILTINS}
        if directory.is_symlink() or directory.is_junction():
            return
        for path in sorted(directory.glob("*.md")):
            try:
                if path.is_symlink() or path.is_junction() or not path.is_file():
                    continue
                with path.open("rb") as file:
                    raw = file.read(16001)
                if len(raw) > 16000:
                    raise ValueError("模板超过 16 KB。")
                command = self.load(path.stem, raw.decode("utf-8-sig"))
                if command.name in self.commands:
                    raise ValueError(f"命令 /{command.name} 已存在，请重命名模板。")
                self.commands[command.name] = command
            except (OSError, ValueError, yaml.YAMLError) as error:
                logger.warning("跳过命令模板 %s：%s", path.name, error)

    @staticmethod
    def load(name: str, source: str) -> Command:
        parts = re.split(r"^---[ \t]*\r?$", source, maxsplit=2, flags=re.MULTILINE)
        if len(parts) != 3 or parts[0] or not NAME.fullmatch(name):
            raise ValueError("文件名或 YAML 前置元数据格式无效。")
        metadata = yaml.safe_load(parts[1])
        if not isinstance(metadata, dict):
            raise ValueError("元数据必须是一个映射。")
        description = metadata.get("description")
        parameters = metadata.get("parameters", [])
        body = parts[2].strip()
        if (not isinstance(description, str) or not description.strip() or len(description) > 160
                or not isinstance(parameters, list) or len(parameters) > 8
                or not all(isinstance(item, str) and PARAMETER.fullmatch(item) for item in parameters)
                or len(set(parameters)) != len(parameters) or not body
                or set(PLACEHOLDER.findall(body)) != set(parameters)):
            raise ValueError("请检查命令描述、参数声明和正文占位符。")
        return Command(name, description.strip(), parameters=tuple(parameters), template=body)

    def list(self, entry: str):
        return [command.public() for command in self.commands.values() if entry in command.entries]

    def resolve(self, text: str, entry: str):
        match = COMMAND.fullmatch(text.strip())
        if not match:
            return {"kind": "text", "text": text}
        name, arguments = match.group(1), match.group(2) or ""
        command = self.commands.get(name)
        if command is None or entry not in command.entries:
            return {"kind": "unknown", "name": name}
        if not command.parameters:
            if arguments:
                raise ValueError(f"/{name} 无需参数。")
            return {"kind": "prompt", "text": command.template} if command.template else {"kind": "builtin", "name": name}
        try:
            values = json.loads(arguments) if arguments else None
        except (ValueError, RecursionError):
            values = None
        if (not isinstance(values, dict) or set(values) != set(command.parameters)
                or not all(isinstance(value, str) and len(value) <= 4000 for value in values.values())):
            raise ValueError(f"请按格式填写参数，每项为不超过 4000 字符的字符串。{command.public()['usage']}")
        expanded = PLACEHOLDER.sub(lambda match: values[match[1]], command.template)
        if len(expanded) > 40000:
            raise ValueError("展开后的消息超过 40000 字符，请缩短模板或参数。")
        return {"kind": "prompt", "text": expanded}
