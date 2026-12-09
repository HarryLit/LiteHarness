"""读取普通 HTML；不执行脚本，也不沿用搜索服务的凭据。"""

import re
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup
from langchain_core.tools import ToolException, tool


MAX_BYTES = 2 * 1024 * 1024


def _validate_url(url: str) -> str:
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError()
        _ = parsed.port
    except ValueError:
        raise ToolException("网页地址必须是有效的 HTTP/HTTPS URL，且不能包含登录凭据") from None
    return url


def _extract(html: bytes, encoding: str | None) -> tuple[str, str]:
    soup = BeautifulSoup(html, "html.parser", from_encoding=encoding)
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    for unwanted in soup.select("script, style, noscript, template, nav, header, footer, aside, [hidden], [aria-hidden='true']"):
        unwanted.decompose()
    root = soup.select_one("main, article, [role='main']") or soup.body or soup
    # 保留代码块中的缩进和换行；其他行只清除首尾空白。
    for code in root.find_all("pre"):
        code.replace_with("\n```\n" + code.get_text() + "\n```\n")
    text = root.get_text("\n", strip=False)
    text = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", text).strip()
    return title, text


@tool
def read_webpage(url: str, start_char: int = 0, max_chars: int = 20000) -> dict:
    """读取 HTTP/HTTPS 网页的标题和正文，用于核实搜索结果或用户提供的链接。

    仅支持普通 HTML，不执行 JavaScript。返回实际来源 URL、正文和截断状态。
    正文较长时用 next_start_char 继续读取；start_char 从 0 开始，max_chars 最大 50000。
    """
    url = _validate_url(url.strip())
    if start_char < 0 or not 1 <= max_chars <= 50000:
        raise ToolException("start_char 必须非负，max_chars 必须在 1～50000 之间")
    try:
        with httpx.Client(timeout=15.0, follow_redirects=False, headers={
            "User-Agent": "LiteHarness/0.1 (webpage reader)", "Accept": "text/html,application/xhtml+xml",
        }) as client:
            current = url
            for redirect in range(6):
                with client.stream("GET", current) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("location")
                        if not location:
                            raise ToolException("网页重定向缺少目标地址")
                        current = _validate_url(urljoin(current, location))
                        continue
                    if response.status_code >= 400:
                        raise ToolException(f"网页读取失败（HTTP {response.status_code}），请尝试其他来源")
                    if response.status_code != 200:
                        raise ToolException(f"网页未返回可读正文（HTTP {response.status_code}）")
                    media_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
                    if media_type not in {"text/html", "application/xhtml+xml"}:
                        raise ToolException("该链接不是 HTML 网页，暂不支持 PDF、图片或其他文件类型")
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > MAX_BYTES:
                            raise ToolException("网页超过 2 MiB 读取上限，请尝试更具体的页面")
                    charset = re.search(r"charset\s*=\s*[\"']?([^\s;\"']+)", response.headers.get("content-type", ""), re.I)
                    title, text = _extract(bytes(body), charset.group(1) if charset else None)
                    if not text:
                        raise ToolException("未提取到网页正文，页面可能需要 JavaScript、登录或包含访问验证，请尝试其他来源")
                    if start_char >= len(text) and start_char:
                        raise ToolException(f"start_char 超出正文长度（{len(text)} 字符），请从 0 开始重新读取")
                    end = min(start_char + max_chars, len(text))
                    return {"requested_url": url, "url": str(response.url), "title": title,
                            "content": text[start_char:end], "total_chars": len(text), "start_char": start_char,
                            "truncated": end < len(text), "next_start_char": end if end < len(text) else None}
            raise ToolException("网页重定向次数过多，请尝试其他来源")
    except httpx.TimeoutException:
        raise ToolException("网页读取超时，请稍后重试或使用其他来源") from None
    except (httpx.RequestError, httpx.InvalidURL, UnicodeError):
        raise ToolException("无法读取网页，请检查地址、网络连接或尝试其他来源") from None
