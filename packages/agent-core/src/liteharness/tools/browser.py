"""A task-scoped connection to an isolated Playwright browser."""

import json
import os
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path

from langchain_core.tools import ToolException, tool

from liteharness.tools.command import stop_process


class BrowserSession:
    def __init__(self, should_stop=lambda: False):
        self.should_stop = should_stop
        self.process = None
        self.lock = threading.Lock()
        self.responses = queue.Queue()

    def _start(self):
        node = shutil.which("node")
        if not node:
            raise ToolException("请安装 Node.js 和项目的 npm 依赖。")
        self.responses = queue.Queue()
        self.process = subprocess.Popen([node, str(Path(__file__).with_name("browser.mjs"))],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            start_new_session=os.name != "nt")

        def read(process, responses):
            try:
                for line in process.stdout:
                    responses.put(line)
            finally:
                responses.put(None)

        threading.Thread(target=read, args=(self.process, self.responses), daemon=True).start()

    def _close(self):
        process, self.process = self.process, None
        if process:
            try:
                try:
                    process.stdin.close()
                except BrokenPipeError:
                    pass
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                stop_process(process)
            finally:
                process.stdout.close()

    def close(self):
        with self.lock:
            self._close()

    def call(self, action, **args):
        with self.lock:
            if self.should_stop():
                raise ToolException("浏览器任务已停止。")
            if self.process is None:
                if action != "open":
                    raise ToolException("请先使用 browser_open 打开页面。")
                self._start()
            try:
                self.process.stdin.write(json.dumps({"action": action, **args}, ensure_ascii=True) + "\n")
                self.process.stdin.flush()
                deadline = time.monotonic() + 22
                while True:
                    if self.should_stop() or time.monotonic() >= deadline:
                        raise ToolException("浏览器操作已停止或超时。")
                    try:
                        line = self.responses.get(timeout=0.1)
                        break
                    except queue.Empty:
                        continue
                if line is None:
                    raise ToolException("浏览器服务退出，请确认已安装 npm 依赖。")
                response = json.loads(line)
            except (OSError, ValueError, ToolException):
                self._close()
                raise
            if not response["ok"]:
                raise ToolException(response["error"])
            return response["result"]

    def tools(self):
        @tool
        def browser_open(url: str) -> dict:
            """打开明确授权的 HTTP(S) 网页，在本任务的独立浏览器中返回页面和元素。"""
            return self.call("open", url=url)

        @tool
        def browser_observe() -> dict:
            """重新观察当前页面。返回 URL、标题、可见文本和本次有效的元素 ID。"""
            return self.call("observe")

        @tool
        def browser_click(element_id: str) -> dict:
            """点击最近一次观察中的元素 ID，返回操作后的页面。"""
            return self.call("click", id=element_id)

        @tool
        def browser_fill(element_id: str, text: str) -> dict:
            """填写最近一次观察中的输入元素。只填写用户已授权的数据。"""
            if len(text) > 4000:
                raise ToolException("单次填写最多 4000 字符。")
            return self.call("fill", id=element_id, text=text)

        @tool
        def browser_scroll(pixels: int) -> dict:
            """在当前页面按 CSS 像素滚动。正值向下，负值向上。"""
            if not -4000 <= pixels <= 4000:
                raise ToolException("滚动范围为 -4000 到 4000 像素。")
            return self.call("scroll", pixels=pixels)

        return [browser_open, browser_observe, browser_click, browser_fill, browser_scroll]
