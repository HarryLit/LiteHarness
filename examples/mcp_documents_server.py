"""A read-only stdio sample. Paths are relative to configured cwd."""
import os
from pathlib import Path

from mcp.server import MCPServer

server = MCPServer("LiteHarness document titles")


@server.tool()
def list_document_titles() -> list[str]:
    """列出 DOCUMENTS_ROOT 目录中 Markdown 文档的文件标题（最多 100 项）。"""
    root = Path(os.environ.get("DOCUMENTS_ROOT", "docs"))
    if not root.is_dir():
        raise ValueError("文档目录不存在。")
    return sorted(path.stem for path in root.glob("*.md") if path.is_file())[:100]


if __name__ == "__main__":
    server.run(transport="stdio")
