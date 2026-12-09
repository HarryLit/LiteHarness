"""将命令捕获的字节流解码为可显示的文本。"""

import codecs
import ctypes
import os
from collections.abc import Iterator
from typing import BinaryIO


PREVIEW_BYTES = 8000
TRUNCATION_MARKER = "\n...[输出已截断]...\n"

BOM_ENCODINGS = (
    (codecs.BOM_UTF32_LE, "utf-32-le"),
    (codecs.BOM_UTF32_BE, "utf-32-be"),
    (codecs.BOM_UTF8, "utf-8"),
    (codecs.BOM_UTF16_LE, "utf-16-le"),
    (codecs.BOM_UTF16_BE, "utf-16-be"),
)


def _guess_utf16(sample: bytes) -> str | None:
    even = sample[::2].count(0)
    odd = sample[1::2].count(0)
    if odd < even:
        stronger, weaker = even, odd
        encoding, line_break = "utf-16-be", b"\x00\r\x00\n"
    else:
        stronger, weaker = odd, even
        encoding, line_break = "utf-16-le", b"\r\x00\n\x00"

    # CJK 字符的高字节通常非零，短行仅凭换行也可以判断字节序。
    if stronger >= 2 and stronger >= 3 * weaker:
        if sample.find(line_break) % 2 == 0 or stronger * 8 >= len(sample):
            return encoding
    return None


def _windows_code_pages() -> tuple[int, ...]:
    if os.name != "nt":
        return ()
    kernel32 = ctypes.WinDLL("kernel32")
    return kernel32.GetConsoleOutputCP(), kernel32.GetOEMCP(), kernel32.GetACP()


def _candidate_encodings(head_sample: bytes, tail_sample: bytes) -> Iterator[str]:
    utf16 = _guess_utf16(head_sample) or _guess_utf16(tail_sample)
    if utf16:
        yield utf16
    yield "utf-8"
    seen = {"utf-8"}
    for page in _windows_code_pages():
        try:
            encoding = codecs.lookup(f"cp{page}").name
        except LookupError:
            continue
        if encoding not in seen:
            seen.add(encoding)
            yield encoding


def _decode_preview(
    file: BinaryIO, size: int, encoding: str, bom_size: int = 0, *, errors: str = "strict",
) -> str:
    file.seek(bom_size)
    if size <= 2 * PREVIEW_BYTES:
        return file.read(size - bom_size).decode(encoding, errors=errors)

    decoder = codecs.getincrementaldecoder(encoding)(errors=errors)
    head = decoder.decode(file.read(PREVIEW_BYTES - bom_size))
    tail_start = size - PREVIEW_BYTES
    while (remaining := tail_start - file.tell()) > 0:
        chunk = file.read(min(64 * 1024, remaining))
        if not chunk:
            break
        decoder.decode(chunk)

    # 保留解码状态以找到尾部边界，省略跨过截断边界的那个字符。
    tail_has_partial_start = bool(decoder.getstate()[0])
    tail = decoder.decode(file.read(PREVIEW_BYTES), final=True)
    if tail_has_partial_start:
        tail = tail[1:]
    return head + TRUNCATION_MARKER + tail


def read_output(file: BinaryIO) -> tuple[str, bool]:
    size = file.seek(0, os.SEEK_END)
    file.seek(0)
    sample = file.read(PREVIEW_BYTES)
    truncated = size > 2 * PREVIEW_BYTES

    for bom, encoding in BOM_ENCODINGS:
        if sample.startswith(bom):
            return _decode_preview(file, size, encoding, len(bom), errors="replace"), truncated

    tail_sample = b""
    if size > PREVIEW_BYTES:
        # 从偶数位置取样，避免把 UTF-16 尾部样本的字节序看反。
        sample_start = (size - PREVIEW_BYTES) & ~1
        file.seek(sample_start)
        tail_sample = file.read(size - sample_start)

    for encoding in _candidate_encodings(sample, tail_sample):
        try:
            return _decode_preview(file, size, encoding), truncated
        except UnicodeDecodeError:
            continue

    return _decode_preview(file, size, "utf-8", errors="replace"), truncated
