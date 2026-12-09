import io
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from langchain_core.messages import HumanMessage, ToolMessage

from liteharness.graph import create_agent_graph
from liteharness.tools.command import read_output
from liteharness.tools.wsl import create_wsl_tool
from test_agent import scripted_model, tool_delta


def command_result(returncode=0):
    return {
        "command": ["wsl.exe"], "cwd": "host-workspace", "returncode": returncode,
        "stdout": "Linux\n", "stderr": "", "timed_out": False,
        "stdout_truncated": False, "stderr_truncated": False,
    }


class WSLTests(unittest.TestCase):
    def test_linux_command_and_directory_are_passed_as_arguments(self):
        host = Mock()
        host.invoke.return_value = command_result()
        with patch("liteharness.tools.wsl.shutil.which", return_value="C:/Windows/wsl.exe"), patch("liteharness.tools.wsl.create_command_tool", return_value=host):
            tool = create_wsl_tool(Path("workspace"))
            result = tool.invoke({"command": ["bash", "-lc", "printf '中文; space'"], "distribution": "RockyLinux", "cwd": "/home/user/a b", "timeout_seconds": 2})
        arguments = host.invoke.call_args.args[0]
        self.assertEqual(arguments["command"], [
            "C:/Windows/wsl.exe", "--distribution", "RockyLinux", "--cd", "/home/user/a b", "--exec",
            "timeout", "--signal=TERM", "--kill-after=1", "2.0", "bash", "-lc", "printf '中文; space'",
        ])
        self.assertEqual(arguments["timeout_seconds"], 7)
        self.assertEqual(result["distribution"], "RockyLinux")
        self.assertEqual(result["cwd"], "/home/user/a b")
        self.assertEqual(result["host_cwd"], "host-workspace")

    def test_uses_ubuntu_home_and_linux_python(self):
        host = Mock()
        host.invoke.return_value = command_result()
        with patch("liteharness.tools.wsl.shutil.which", return_value="wsl.exe"), patch("liteharness.tools.wsl.create_command_tool", return_value=host):
            result = create_wsl_tool(Path("workspace")).invoke({"command": ["python3", "--version"]})
        arguments = host.invoke.call_args.args[0]["command"]
        self.assertIn("Ubuntu", arguments)
        self.assertIn("~", arguments)
        self.assertEqual(arguments[-2:], ["python3", "--version"])
        self.assertFalse(result["timed_out"])

    def test_linux_timeout_and_error_exit_codes(self):
        for returncode in [124, 137, 7, 127]:
            host = Mock()
            host.invoke.return_value = command_result(returncode)
            with self.subTest(returncode=returncode), patch("liteharness.tools.wsl.shutil.which", return_value="wsl.exe"), patch("liteharness.tools.wsl.create_command_tool", return_value=host):
                result = create_wsl_tool(Path("workspace")).invoke({"command": ["sleep", "30"]})
            self.assertEqual(result["timed_out"], returncode in {124, 137})
            self.assertEqual(result["returncode"], returncode)

    def test_missing_wsl_and_invalid_arguments(self):
        with patch("liteharness.tools.wsl.shutil.which", return_value=None):
            with self.assertRaises(FileNotFoundError):
                create_wsl_tool(Path("workspace")).invoke({"command": ["pwd"]})
        with patch("liteharness.tools.wsl.shutil.which", return_value="wsl.exe"):
            tool = create_wsl_tool(Path("workspace"))
            for arguments in [{"command": []}, {"command": ["pwd"], "distribution": ""}, {"command": ["pwd"], "timeout_seconds": 0}]:
                with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                    tool.invoke(arguments)

    def test_wsl_diagnostic_output_is_decoded(self):
        message = "访问被拒绝 Wsl/E_ACCESSDENIED\r\n"
        for encoding in ["utf-8", "utf-16-le", "utf-16"]:
            with self.subTest(encoding=encoding):
                self.assertEqual(read_output(io.BytesIO(message.encode(encoding))), (message, False))

    def test_agent_can_invoke_wsl_tool(self):
        host = Mock()
        host.invoke.return_value = command_result()
        with patch("liteharness.tools.wsl.shutil.which", return_value="wsl.exe"), patch("liteharness.tools.wsl.create_command_tool", return_value=host), scripted_model([
            [tool_delta("run_wsl_command", {"command": ["uname", "-s"]}, "wsl")],
            [{"content": "已在WSL中执行，系统为Linux。"}],
        ]) as (model, requests):
            result = create_agent_graph(model, [create_wsl_tool(Path("workspace"))]).invoke({"messages": [HumanMessage(content="在WSL中查看系统")]})
        host.invoke.assert_called_once()
        tool_result = next(message for message in result["messages"] if isinstance(message, ToolMessage))
        self.assertEqual(tool_result.tool_call_id, "wsl")
        self.assertIn("Linux", requests[-1]["messages"][-1]["content"])


if __name__ == "__main__":
    unittest.main()
