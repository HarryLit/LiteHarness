import contextlib
import io
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import psutil
from apps.cli import main as cli
from liteharness.runtime_environment import describe_environment, detect_launch_shell
from test_agent import scripted_model


class RuntimeEnvironmentTests(unittest.TestCase):
    def test_detects_nearest_shell_in_parent_chain(self):
        processes = []
        for name in ["python.exe", "pwsh.exe", "cmd.exe"]:
            process = Mock()
            process.name.return_value = name
            process.exe.return_value = f"C:/shells/{name}"
            processes.append(process)
        with patch("liteharness.runtime_environment.psutil.Process") as process:
            process.return_value.parents.return_value = processes
            self.assertEqual(detect_launch_shell(), ("pwsh", "C:/shells/pwsh.exe"))

    def test_inaccessible_parent_is_skipped(self):
        inaccessible, bash = Mock(), Mock()
        inaccessible.name.side_effect = psutil.AccessDenied(1)
        bash.name.return_value = "bash"
        bash.exe.return_value = "/bin/bash"
        with patch("liteharness.runtime_environment.psutil.Process") as process:
            process.return_value.parents.return_value = [inaccessible, bash]
            self.assertEqual(detect_launch_shell(), ("bash", "/bin/bash"))
            process.return_value.parents.side_effect = psutil.AccessDenied(1)
            self.assertIsNone(detect_launch_shell())

    def test_unknown_launch_shell_is_separate_from_recommended_shell(self):
        for system, program, executable in [
            ("Windows", "pwsh", "C:/shells/pwsh.exe"),
            ("Darwin", "bash", "/bin/bash"),
            ("Linux", "bash", "/usr/bin/bash"),
        ]:
            with self.subTest(system=system), patch("liteharness.runtime_environment.platform.system", return_value=system), patch("liteharness.runtime_environment.shutil.which", side_effect=lambda name: executable if name == program else None), patch("liteharness.runtime_environment.detect_launch_shell", return_value=None):
                text = describe_environment(Path("workspace"))
                self.assertIn(f"操作系统 {system}", text)
                self.assertIn("启动 CLI 的 Shell 未检测到", text)
                self.assertIn(f"推荐使用的 Shell {program}", text)

    def test_detected_shell_is_used_when_absent_from_path(self):
        with patch("liteharness.runtime_environment.shutil.which", return_value=None), patch("liteharness.runtime_environment.detect_launch_shell", return_value=("zsh", "/bin/zsh")):
            text = describe_environment(Path("workspace"))
        self.assertIn("启动 CLI 的 Shell zsh（/bin/zsh，父进程链检测）", text)
        self.assertIn("推荐使用的 Shell zsh（/bin/zsh）", text)

    def test_missing_shell_programs_do_not_prevent_startup(self):
        with patch("liteharness.runtime_environment.shutil.which", return_value=None), patch("liteharness.runtime_environment.detect_launch_shell", return_value=None):
            text = describe_environment(Path("workspace"))
        self.assertIn("推荐使用的 Shell 未检测到", text)
        self.assertIn("Python 解释器", text)

    def test_environment_is_printed_and_sent_to_model_after_new(self):
        environment = "运行环境\n- 操作系统 TestOS\n- 启动 CLI 的 Shell test-shell"
        with TemporaryDirectory() as directory, scripted_model([
            [{"content": "你好"}], [{"content": "新会话你好"}],
        ]) as (model, requests):
            with patch.object(cli, "describe_environment", return_value=environment) as describe, patch("builtins.input", side_effect=["你好", "/new", "你好", "/exit"]), contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(cli.chat(model, workspace=Path(directory)), 0)
            describe.assert_called_once_with(Path(directory).resolve())
            self.assertIn(environment, output.getvalue())
            for request in requests:
                self.assertEqual(request["messages"][0]["role"], "system")
                self.assertIn(environment, request["messages"][0]["content"])
            self.assertEqual([message["role"] for message in requests[-1]["messages"]], ["system", "user"])


if __name__ == "__main__":
    unittest.main()
