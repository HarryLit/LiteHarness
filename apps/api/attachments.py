import base64
import hashlib
import os
import re
import tempfile
from pathlib import Path

from langchain_core.messages import BaseMessage, HumanMessage


class AttachmentStore:
    def __init__(self, directory: Path):
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)

    def path(self, identifier: str) -> Path:
        if not re.fullmatch(r"[a-f0-9]{64}\.(png|jpeg|webp|gif)", identifier):
            raise ValueError("无效的附件 ID")
        return self.directory / identifier

    def save(self, data: bytes, image_format: str) -> str:
        identifier = f"{hashlib.sha256(data).hexdigest()}.{image_format}"
        path = self.path(identifier)
        # 内容寻址；同内容并发写入相同字节，不覆盖已有的完整文件。
        descriptor, temporary = tempfile.mkstemp(dir=self.directory)
        try:
            with os.fdopen(descriptor, "wb") as output:
                output.write(data)
            os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)
        return f"/api/attachments/{identifier}"

    def resolve(self, messages: list[BaseMessage]) -> list[BaseMessage]:
        prepared = []
        for message in messages:
            if not isinstance(message.content, list):
                prepared.append(message)
                continue
            content = []
            image_number = 0
            for block in message.content:
                if isinstance(block, dict) and block.get("type") == "image_url":
                    if isinstance(message, HumanMessage):
                        image_number += 1
                        content.append({"type": "text", "text": f"Image {image_number}:"})
                    url = block["image_url"]["url"]
                    if url.startswith("/api/attachments/"):
                        identifier = url.removeprefix("/api/attachments/")
                        encoded = base64.b64encode(self.path(identifier).read_bytes()).decode("ascii")
                        block = {**block, "image_url": {**block["image_url"], "url": f"data:image/{identifier.rsplit('.', 1)[1]};base64,{encoded}"}}
                content.append(block)
            prepared.append(message.model_copy(update={"content": content}))
        return prepared

    def migrate(self, messages: list[BaseMessage]) -> list[BaseMessage]:
        """把旧检查点里的内嵌图片转为内容寻址附件，重复运行不会重复保存。"""
        migrated = []
        for message in messages:
            if not isinstance(message.content, list):
                migrated.append(message)
                continue
            content = []
            for block in message.content:
                if isinstance(block, dict) and block.get("type") == "image_url":
                    url = block["image_url"]["url"]
                    match = re.fullmatch(r"data:image/(png|jpeg|webp|gif);base64,(.+)", url, re.S)
                    if match:
                        data = base64.b64decode(match.group(2), validate=True)
                        reference = self.save(data, match.group(1))
                        block = {**block, "image_url": {**block["image_url"], "url": reference}}
                content.append(block)
            migrated.append(message.model_copy(update={"content": content}))
        return migrated
