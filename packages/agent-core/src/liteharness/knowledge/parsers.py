from dataclasses import dataclass
from pathlib import Path
from zipfile import ZipFile

from docx import Document
from docx.text.paragraph import Paragraph
from pypdf import PdfReader

FILE_EXTENSIONS = {".txt", ".md", ".markdown", ".pdf", ".docx"}
MAX_PARSED_CHARS = 5 * 1024 * 1024


class ParseError(ValueError):
    pass


@dataclass(frozen=True)
class Section:
    text: str
    page: int | None = None


def parse_document(path: Path, filename: str, stopped) -> list[Section]:
    extension = Path(filename).suffix.lower()
    try:
        if extension == ".pdf":
            with path.open("rb") as stream:
                reader = PdfReader(stream)
                if reader.is_encrypted:
                    raise ParseError("请解除 PDF 的密码保护后重新上传。")
                if len(reader.pages) > 500:
                    raise ParseError("PDF 最多支持 500 页。")
                sections = []
                size = 0
                for number, page in enumerate(reader.pages, 1):
                    if stopped():
                        raise ParseError("资料处理已中断。")
                    text = page.extract_text() or ""
                    size += len(text)
                    if size > MAX_PARSED_CHARS:
                        raise ParseError("提取的正文过长。")
                    if text.strip():
                        sections.append(Section(text, number))
                return sections
        if extension == ".docx":
            with ZipFile(path) as archive:
                if sum(item.file_size for item in archive.infolist()) > 32 * 1024 * 1024:
                    raise ParseError("Word 文件解压后过大。")
            with path.open("rb") as stream:
                document = Document(stream)
                blocks = []
                for item in document.iter_inner_content():
                    if isinstance(item, Paragraph):
                        blocks.append(item.text)
                    else:
                        blocks.extend("\t".join(cell.text for cell in row.cells) for row in item.rows)
                body = "\n".join(blocks)
                if len(body) > MAX_PARSED_CHARS:
                    raise ParseError("提取的正文过长。")
                return [Section(body)]
        return [Section(path.read_text(encoding="utf-8-sig"))]
    except ParseError:
        raise
    except UnicodeDecodeError as error:
        raise ParseError("无法读取文件，请转换为 UTF-8 后重新上传。") from error
    except Exception as error:
        raise ParseError("无法读取原文件，请检查文件格式后重试。") from error
