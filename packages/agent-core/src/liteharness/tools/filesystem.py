"""文件工具通过闭包共享工作目录，避免修改进程的当前目录。"""

import os
import tempfile
import threading
from pathlib import Path

from langchain_core.tools import BaseTool, tool


def resolve_path(workspace: Path, path: str) -> Path:
    target = Path(path).expanduser()
    return (target if target.is_absolute() else workspace / target).resolve()


def write_text(path: Path, content: str) -> None:
    """先写入同目录临时文件，写入成功后替换目标文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False
        ) as file:
            temporary = Path(file.name)
            file.write(content)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def create_file_tools(workspace: Path, folders: list[str] | None = None) -> list[BaseTool]:
    from liteharness.workspaces import WorkspaceScope
    scope = WorkspaceScope(folders) if folders else None
    def resolve(path, folder="", *, write=False):
        return scope.resolve(path, folder, explicit=write) if scope else resolve_path(workspace, path)
    edit_lock = threading.Lock()

    @tool
    def list_directory(path: str = ".", max_entries: int = 200) -> dict:
        """列出目录直属的文件和子目录。相对路径基于工作目录，支持绝对路径。"""
        if max_entries < 1:
            raise ValueError("max_entries 必须大于 0。")
        directory = resolve(path)
        entries = sorted(
            directory.iterdir(), key=lambda entry: (not entry.is_dir(), entry.name.lower())
        )
        return {
            "path": str(directory),
            "entries": [
                {"name": entry.name, "type": "directory" if entry.is_dir() else "file"}
                for entry in entries[:max_entries]
            ],
            "truncated": len(entries) > max_entries,
        }

    @tool
    def read_file(
        path: str,
        start_line: int = 1,
        end_line: int | None = None,
        max_chars: int = 20000,
    ) -> dict:
        """读取 UTF-8 文本，行号从 1 开始且包含 end_line。

        默认读取最多 200 行和 20000 字符，可指定行号和 max_chars。
        相对路径基于工作目录。
        """
        if start_line < 1 or (end_line is not None and end_line < start_line):
            raise ValueError("行号必须从 1 开始，end_line 不能小于 start_line。")
        if max_chars < 1:
            raise ValueError("max_chars 必须大于 0。")
        target = resolve(path)
        last_line = end_line if end_line is not None else start_line + 199
        parts = []
        length = 0
        truncated = False
        returned_end = start_line - 1
        with target.open(encoding="utf-8-sig", newline="") as file:
            for number, line in enumerate(file, start=1):
                if number < start_line:
                    continue
                if number > last_line:
                    truncated = True
                    break
                if length + len(line) > max_chars:
                    parts.append(line[:max_chars - length])
                    returned_end = number
                    truncated = True
                    break
                parts.append(line)
                length += len(line)
                returned_end = number
        return {
            "path": str(target),
            "content": "".join(parts),
            "start_line": start_line,
            "end_line": returned_end,
            "truncated": truncated,
        }

    @tool
    def write_file(path: str, content: str, folder: str = "") -> dict:
        """创建或覆盖 UTF-8 文件。必须传 folder 为系统列出的允许文件夹绝对路径，path 相对于该文件夹。自动创建父目录。"""
        target = resolve(path, folder, write=True)
        with edit_lock:
            write_text(target, content)
        return {"path": str(target), "characters_written": len(content)}

    @tool
    def replace_text(
        path: str, old_text: str, new_text: str, expected_count: int = 1, folder: str = ""
    ) -> dict:
        """精确替换 UTF-8 文件中的文本，folder 必须指定允许的目标文件夹。默认要求旧文本恰好出现一次。匹配数量不同则报错，原文件保持完整。"""
        if not old_text or expected_count < 1:
            raise ValueError("old_text 不能为空，expected_count 必须大于 0。")
        target = resolve(path, folder, write=True)
        with edit_lock:
            with target.open(encoding="utf-8-sig", newline="") as file:
                content = file.read()
            actual_count = content.count(old_text)
            if actual_count != expected_count:
                raise ValueError(
                    f"旧文本实际出现 {actual_count} 次，预期 {expected_count} 次，请重新读取文件确认。"
                )
            write_text(target, content.replace(old_text, new_text))
        return {"path": str(target), "replacements": actual_count}

    @tool
    def search_text(query: str, path: str = ".", max_results: int = 100) -> dict:
        """在 UTF-8 文件或目录中递归搜索字面关键词，返回文件、行号和匹配行。跳过非 UTF-8 文件以及 .git、.venv、node_modules、__pycache__ 目录。"""
        if not query or max_results < 1:
            raise ValueError("query 不能为空，max_results 必须大于 0。")
        target = resolve(path)
        if not target.exists():
            raise FileNotFoundError(str(target))
        matches = []
        skipped = []

        def files():
            if target.is_file():
                yield target
                return
            for directory, subdirectories, filenames in os.walk(target, followlinks=False):
                subdirectories[:] = sorted(
                    name for name in subdirectories
                    if name not in {".git", ".venv", "node_modules", "__pycache__"}
                )
                for name in sorted(filenames):
                    yield Path(directory) / name

        for file_path in files():
            try:
                if scope:
                    scope.resolve(str(file_path))
                with file_path.open(encoding="utf-8-sig") as file:
                    for number, line in enumerate(file, start=1):
                        if query in line:
                            if len(matches) == max_results:
                                return {
                                    "matches": matches,
                                    "truncated": True,
                                    "skipped_files": skipped,
                                }
                            matches.append({
                                "path": str(file_path),
                                "line": number,
                                "text": line.rstrip("\r\n")[:1000],
                            })
            except (UnicodeError, OSError, ValueError):
                skipped.append(str(file_path))
        return {"matches": matches, "truncated": False, "skipped_files": skipped}

    if scope:
        # Keep legacy standalone tools compatible, but require folder in scoped tool schemas.
        from pydantic import create_model
        write_file.args_schema = create_model("ScopedWriteFile", path=(str, ...), content=(str, ...), folder=(str, ...))
        replace_text.args_schema = create_model("ScopedReplaceText", path=(str, ...), old_text=(str, ...), new_text=(str, ...), expected_count=(int, 1), folder=(str, ...))
    return [list_directory, read_file, write_file, replace_text, search_text]
