"""收集启动环境，供终端展示与模型系统提示词共用。"""

import platform
import shutil
import sys
from pathlib import Path

import psutil


SHELL_NAMES = ("pwsh", "powershell", "cmd", "bash", "zsh", "fish", "sh", "dash", "ksh", "tcsh", "csh")


def detect_launch_shell() -> tuple[str, str] | None:
    """返回父进程链中最近的 Shell 名称与程序路径。"""
    try:
        parents = psutil.Process().parents()
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return None
    for process in parents:
        try:
            name = process.name().lower().removesuffix(".exe")
            if name in SHELL_NAMES:
                executable = process.exe()
                # 部分 Windows 运行环境返回的进程路径缺少盘符。
                if executable.startswith("\\") and not Path(executable).drive:
                    executable = shutil.which(name) or executable
                return name, executable
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return None


def describe_environment(workspace: Path) -> str:
    system = platform.system()
    shells = {}
    for name in SHELL_NAMES:
        executable = shutil.which(name)
        if executable:
            shells[name] = executable
    launch_shell = detect_launch_shell()
    if launch_shell:
        name, executable = launch_shell
        shells.setdefault(name, executable)
        launch_description = f"{name}（{executable}，父进程链检测）"
        preferred = launch_shell
    else:
        launch_description = "未检测到"
        priority = ("pwsh", "powershell", "cmd") if system == "Windows" else ("bash", "sh", "zsh")
        preferred = next(((name, shells[name]) for name in priority if name in shells), None)

    lines = [
        "运行环境",
        f"- 操作系统 {system} {platform.release()}（{platform.machine()}）",
        f"- 启动 CLI 的 Shell {launch_description}",
        "- 检测到的 Shell 程序（PATH 查找及父进程检测）",
    ]
    lines.extend(f"  - {name}（{executable}）" for name, executable in shells.items())
    if not shells:
        lines.append("  - 未检测到")
    preferred_description = f"{preferred[0]}（{preferred[1]}）" if preferred else "未检测到"
    lines.extend([
        f"- 推荐使用的 Shell {preferred_description}",
        f"- Python 解释器 {sys.executable}",
        f"- Python 版本 {platform.python_version()}",
        f"- 进程当前目录 {Path.cwd()}",
        f"- 文件和命令工具的默认工作目录 {workspace.resolve()}",
        "run_command 接收命令参数列表。使用 Shell 语法时显式调用对应 Shell，"
        "例如 PowerShell 使用 -Command，cmd 使用 /c，bash 使用 -c。"
        "python/python3 自动使用以上 Python 解释器。",
    ])
    wsl = shutil.which("wsl") if system == "Windows" else None
    if wsl:
        lines.append(
            f"WSL 程序 {wsl}。可用 run_wsl_command 在 Linux 中执行命令，"
            "默认发行版 Ubuntu，默认 Linux 工作目录 ~，可指定 distribution 和 cwd。"
            "需要查询发行版时，用 run_command 执行 ['wsl', '--list', '--verbose']。"
        )
    return "\n".join(lines)
