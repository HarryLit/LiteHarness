"""通过明确的参数列表运行命令，并保留实际执行反馈。"""

import math
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

from langchain_core.tools import BaseTool, tool

from liteharness.tools.command_output import read_output
from liteharness.tools.filesystem import resolve_path
from liteharness.python_executable import child_python


def windows_command_line(arguments: list[str]) -> list[str] | str:
    if Path(arguments[0]).name.lower() not in {"cmd", "cmd.exe"}:
        return arguments
    for index, option in enumerate(arguments[1:], start=1):
        if option.lower() not in {"/c", "/k"} or index + 1 == len(arguments):
            continue
        command = arguments[index + 1:]
        # CMD parses the text after /c or /k itself. CRT escaping would turn
        # embedded double quotes into backslash-quote, which CMD reads literally.
        if len(command) == 1:
            script = command[0]
        else:
            script = " ".join(
                argument if '"' in argument or (argument and not any(c.isspace() for c in argument))
                else f'"{argument}"'
                for argument in command
            )
        return f"{subprocess.list2cmdline(arguments[:index + 1])} {script}"
    return arguments


def stop_process(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW, timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
        if process.poll() is None:
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait()


def create_command_tool(workspace: Path, folders: list[str] | None = None, *, approve_command=None, full_access=False) -> BaseTool:
    from liteharness.workspaces import WorkspaceScope
    scope = WorkspaceScope(folders) if folders else None

    @tool
    def run_command(
        command: list[str], cwd: str = ".", timeout_seconds: float = 30
    ) -> dict:
        """在工作目录执行参数列表形式的命令，返回退出码、stdout、stderr、超时和截断标记。

        python/python3 自动替换为当前虚拟环境的解释器。
        默认超时 30 秒，输出保留头尾各最多 8000 字节。
        需要 PowerShell 语法时显式传入 ['powershell', '-NoProfile', '-Command', '命令']。
        需要 CMD 语法时传入 ['cmd', '/c', '完整命令']，路径双引号写在命令字符串内。
        """
        if not command or not command[0].strip():
            raise ValueError("command 必须包含可执行程序及可选参数。")
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds 必须是大于 0 的有限数。")
        def command_directory():
            allowed = full_access() if callable(full_access) else full_access
            return scope.resolve(cwd, full_access=allowed) if scope else resolve_path(workspace, cwd)

        directory = command_directory()
        arguments = list(command)
        if arguments[0].lower() in {"python", "python3", "python.exe", "python3.exe"}:
            arguments[0] = child_python()
        if approve_command is not None:
            approve_command("执行命令", directory, command=arguments)
            if command_directory() != directory:
                raise ValueError("命令启动目录已变化，请重新申请执行。")
        environment = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
        invocation = arguments
        if os.name == "nt":
            invocation = windows_command_line(arguments)
            options = {
                "creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
            }
        else:
            options = {"start_new_session": True}
        with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
            process = subprocess.Popen(
                invocation, cwd=directory, env=environment,
                stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr, **options,
            )
            timed_out = False
            try:
                process.wait(timeout=timeout_seconds)
            except subprocess.TimeoutExpired:
                timed_out = True
                stop_process(process)
            except BaseException:
                stop_process(process)
                raise
            out, out_truncated = read_output(stdout)
            err, err_truncated = read_output(stderr)
        return {
            "command": arguments,
            "cwd": str(directory),
            "returncode": process.returncode,
            "stdout": out,
            "stderr": err,
            "timed_out": timed_out,
            "stdout_truncated": out_truncated,
            "stderr_truncated": err_truncated,
        }

    return run_command
