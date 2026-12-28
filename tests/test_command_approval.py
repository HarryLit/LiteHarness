import os
import unittest

from apps.api.command_approval import command_rules


class CommandApprovalTests(unittest.TestCase):
    def test_argv_matches_the_first_word_regardless_of_arguments(self):
        for name in ("git", "rm", "ls", "custom-tool"):
            with self.subTest(name=name):
                self.assertEqual(command_rules([name]), command_rules([name, "another-argument"]))
        self.assertNotEqual(command_rules(["git", "status"]), command_rules(["another/git", "status"]))
        self.assertNotEqual(command_rules(["git", "status"]), command_rules(["ls"]))

    def test_bash_uses_shell_syntax_for_literal_operators(self):
        rules = command_rules(["bash", "-c", """echo 'a && b'; git status --short"""])
        self.assertEqual(list(rules.values()), ["echo（任意参数）", "git（任意参数）"])
        self.assertEqual(
            command_rules(["bash", "-c", "rm file.txt && ls -a"]),
            command_rules(["bash", "-c", "rm another.txt && ls -l"]),
        )
        for script in (
            "cd folder && git status --short",
            "git status > file && echo done",
            'echo "$(git status)" && git status',
            "bash -c 'echo nested' && git status",
            "echo broken &&",
        ):
            with self.subTest(script=script):
                self.assertEqual(list(command_rules(["bash", "-c", script]).values()), ["完整命令与参数"])

    @unittest.skipUnless(os.name == "nt", "CMD is only run as a shell on Windows")
    def test_cmd_preserves_a_quoted_query_and_falls_back_for_dynamic_syntax(self):
        curl = 'curl.exe -sS "https://example.invalid/?a=1&b=2" -o result.txt'
        rules = command_rules(["cmd", "/c", f"{curl} && dir /b"])
        self.assertEqual(list(rules.values()), ["curl.exe（任意参数）", "dir（任意参数）"])
        self.assertEqual(rules, command_rules(["cmd", "/c", f"{curl} && DIR /s"]))
        for script in ("echo %TEMP% && dir", "echo a^&b && dir", "set X=1 && dir", "dir | echo done"):
            with self.subTest(script=script):
                self.assertEqual(list(command_rules(["cmd", "/c", script]).values()), ["完整命令与参数"])
