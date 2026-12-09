"""通过博查 Web Search API 搜索网页。

官方接口文档见 https://docs.bocha.cn/api/web-search.md。
"""

from typing import Annotated, Literal
from urllib.parse import urlsplit

import httpx
from langchain_core.tools import BaseTool, ToolException, tool
from pydantic import Field


BOCHA_WEB_SEARCH_URL = "https://api.bocha.cn/v1/web-search"
Freshness = Literal["noLimit", "oneDay", "oneWeek", "oneMonth", "oneYear"]


def _check_status(code: int, source: str) -> None:
    if code == 200:
        return
    message = {
        400: "请检查搜索参数和 BOCHA_API_KEY 配置",
        401: "请检查 BOCHA_API_KEY 是否有效",
        403: "博查账户余额不足，请充值后重试",
        429: "已达到请求频率或配额限制，请稍后再试",
    }.get(code, "请检查博查服务状态")
    raise ToolException(f"博查搜索失败（{source} {code}），{message}")


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _parse_results(response: httpx.Response, count: int) -> list[dict[str, str]]:
    invalid = "博查搜索返回了无法解析的数据"
    try:
        payload = response.json()
    except ValueError:
        raise ToolException(invalid) from None
    if not isinstance(payload, dict):
        raise ToolException(invalid)
    if "code" in payload:
        code = payload["code"]
        if isinstance(code, str) and len(code) == 3 and code.isascii() and code.isdecimal():
            code = int(code)
        if type(code) is not int:
            raise ToolException(invalid)
        _check_status(code, "API")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ToolException(invalid)
    pages = data.get("webPages")
    if pages is None:
        return []
    if not isinstance(pages, dict) or not isinstance(pages.get("value"), list):
        raise ToolException(invalid)

    results = []
    for page in pages["value"]:
        if not isinstance(page, dict):
            continue
        url = _text(page.get("url"))
        try:
            parsed = urlsplit(url)
        except ValueError:
            continue
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            continue
        results.append({
            "title": _text(page.get("name")) or url,
            "url": url,
            "snippet": _text(page.get("summary")) or _text(page.get("snippet")),
            "site_name": _text(page.get("siteName")),
            "published_at": _text(page.get("datePublished")),
        })
        if len(results) == count:
            break
    return results


def create_web_search_tool(api_key: str) -> BaseTool:
    @tool
    def web_search(
        query: str,
        count: Annotated[int, Field(ge=1, le=50)] = 5,
        freshness: Freshness = "noLimit",
        summary: Annotated[bool, Field(description=(
            "是否请求较长的网页摘要。需要了解内容或比较来源时用 true；"
            "只需找链接或简短描述时可用 false；不确定时用 true 或省略此参数。"
        ))] = True,
    ) -> dict[str, str | list[dict[str, str]]]:
        """搜索公开网页，返回标题、来源链接、摘要及可用的发布时间。

        query 是搜索词，count 是结果数，freshness 限定网页的时间范围。
        搜索结果是网页摘要。引用搜索结果时使用其真实链接。
        """
        query = query.strip()
        if not query:
            raise ToolException("请输入搜索词")
        if not api_key:
            raise ToolException("联网搜索需要配置 BOCHA_API_KEY，请在 .env 或启动环境中设置后重启")
        try:
            response = httpx.post(
                BOCHA_WEB_SEARCH_URL,
                headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
                json={"query": query, "summary": summary, "count": count, "freshness": freshness},
                timeout=10.0,
                follow_redirects=False,
            )
        except httpx.TimeoutException:
            raise ToolException("博查搜索请求超时，请稍后再试") from None
        except (httpx.RequestError, UnicodeEncodeError):
            raise ToolException("无法发送博查搜索请求，请检查网络连接和密钥配置") from None
        _check_status(response.status_code, "HTTP")
        return {"query": query, "results": _parse_results(response, count)}

    return web_search
