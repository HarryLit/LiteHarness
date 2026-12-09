"""通过 Windows 的 wsl.exe 在指定 Linux 发行版中执行命令。"""

import math
import shutil
from pathlib import Path

from langchain_core.tools import BaseTool, tool

from liteharness.tools.command import create_command_tool


def create_wsl_tool(workspace: Path) -> BaseTool:
    host_command = create_command_tool(workspace)

    @tool
    def run_wsl_command(
        command: list[str],
        distribution: str = "Ubuntu",
        cwd: str = "~",
        timeout_seconds: float = 30,
    ) -> dict:
        """在指定 WSL Linux 发行版执行命令参数列表，默认 Ubuntu，默认工作目录为 Linux 用户主目录。

        cwd 使用 Linux 路径，例如 /mnt/f/github/LiteHarness/workspace。
        Shell 语法使用 ['bash', '-lc', '命令']。Python 使用发行版中的 python3。
        Linux 端需提供 GNU timeout，超时会结束该命令及其普通子进程。
        返回退出码、stdout、stderr、超时及截断标记。
        """
        executable = shutil.which("wsl")
        if executable is None:
            raise FileNotFoundError("未找到 wsl.exe，请确认本机已安装 WSL。")
        if not command or not command[0].strip():
            raise ValueError("command 必须包含 Linux 可执行程序及可选参数。")
        if not distribution.strip() or not cwd.strip():
            raise ValueError("distribution 和 cwd 不能为空。")
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds 必须是大于 0 的有限数。")

        arguments = [
            executable, "--distribution", distribution, "--cd", cwd, "--exec",
            "timeout", "--signal=TERM", "--kill-after=1", str(timeout_seconds),
            *command,
        ]
        # 多留启动与清理时间，优先由 Linux timeout 清理 Linux 进程。
        result = host_command.invoke({
            "command": arguments,
            "timeout_seconds": timeout_seconds + 5,
        })
        result["timed_out"] = result["timed_out"] or result["returncode"] in {124, 137}
        result["distribution"] = distribution
        result["host_cwd"] = result["cwd"]
        result["cwd"] = cwd
        return result

    return run_wsl_command
