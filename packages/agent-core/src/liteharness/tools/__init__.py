"""各执行流程共用的工具列表。"""

import logging
import math
import os
import shutil
from datetime import datetime
from pathlib import Path

from dotenv import dotenv_values
from langchain_core.tools import BaseTool, tool

from liteharness.config import load_bocha_api_key
from liteharness.tools.command import create_command_tool
from liteharness.tools.filesystem import create_file_tools
from liteharness.tools.location import create_location_tool
from liteharness.tools.web_search import create_web_search_tool
from liteharness.tools.webpage import read_webpage
from liteharness.tools.wsl import create_wsl_tool
from liteharness.tools.browser import BrowserSession
from liteharness.tools.desktop import DesktopSession


class InteractiveTools:
    def __init__(self, env_file, should_stop, *, local=True, vision=True):
        settings = {**dotenv_values(env_file, encoding="utf-8-sig"), **os.environ}
        self.browser = BrowserSession(should_stop) if local and settings.get("LITEHARNESS_BROWSER_ENABLED") == "1" else None
        self.desktop = DesktopSession(should_stop) if (local and vision and os.name == "nt"
            and settings.get("LITEHARNESS_DESKTOP_ENABLED") == "1") else None

    def tools(self):
        return [*(self.browser.tools() if self.browser else []), *(self.desktop.tools() if self.desktop else [])]

    def prepare(self, messages):
        return self.desktop.add_observation(messages) if self.desktop else messages

    def close(self):
        if self.browser:
            self.browser.close()


@tool
def get_current_time() -> str:
    """获取运行电脑当前的本地日期和时间，返回包含 UTC 偏移的 ISO 时间。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


@tool
def add_numbers(a: int | float, b: int | float) -> int | float:
    """计算两个有限数 a 和 b 的和，返回实际计算结果。"""
    result = a + b
    if not all(isinstance(number, int) or math.isfinite(number) for number in (a, b, result)):
        raise ValueError("加法的参数和结果必须是有限数。")
    return result


def get_tools(workspace: Path | None = None, *, env_file: Path = Path(".env"), folders: list[str] | None = None) -> list[BaseTool]:
    directory = (workspace if workspace is not None else Path.cwd() / "workspace").resolve()
    directory.mkdir(parents=True, exist_ok=True)
    tools = [get_current_time, add_numbers, *create_file_tools(directory, folders), create_command_tool(directory, folders)]
    if not folders and os.name == "nt" and shutil.which("wsl"):
        tools.append(create_wsl_tool(directory))
    tools.append(create_web_search_tool(load_bocha_api_key(env_file)))
    tools.append(read_webpage)
    tools.append(create_location_tool())
    return tools


def format_tool_error(error: Exception) -> str:
    logging.getLogger(__name__).warning("工具执行失败：%s", error)
    return f"工具执行失败：{error}。请检查工具名称和参数后重试。"
