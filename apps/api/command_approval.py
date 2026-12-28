"""Build first-word conversation approval rules for commands."""

import os
import re
from pathlib import Path


_OPERATOR = re.compile(r"&&|\|\||[&;]")
_CMD_WORD = re.compile(r'"[^"\r\n]*"|[\w./:\\=+@,-]+')
_BASH_WORD = re.compile(r"""'[^'\r\n]*'|"[^"\r\n$`\\!]*"|[\w./:=+@,-]+""")
_SHELL_HEAD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]*(?:\.[Ee][Xx][Ee])?")
_SHELLS = {"bash", "cmd", "dash", "fish", "ksh", "powershell", "pwsh", "sh", "zsh"}
# Shell syntax and builtins that can change how later commands are interpreted
# stay part of the exact approval for the whole invocation.
_CMD_OPAQUE = {
    "call", "cd", "chdir", "doskey", "endlocal", "exit", "for", "goto", "if",
    "path", "popd", "pushd", "set", "setlocal", "shift", "start",
}
_BASH_OPAQUE = {
    "alias", "builtin", "cd", "command", "declare", "do", "done", "elif", "else",
    "enable", "esac", "eval", "exec", "exit", "export", "fi", "for", "function",
    "hash", "if", "let", "local", "popd", "pushd", "read", "readonly", "select",
    "set", "shift", "shopt", "source", "then", "trap", "type", "typeset",
    "unalias", "unset", "until", "while", "case", "coproc", "time",
}


def _shell_heads(script: str, *, cmd: bool) -> list[str] | None:
    if cmd and (script.startswith('"') or any(char in script for char in "%!^\r\n")):
        # CMD can strip command-line quotes and expand variables before parsing.
        return None
    word_pattern = _CMD_WORD if cmd else _BASH_WORD
    operators = {"&&", "||", "&"} if cmd else {"&&", "||", ";"}
    opaque = _CMD_OPAQUE if cmd else _BASH_OPAQUE
    heads = []
    position = 0
    while position < len(script):
        head = None
        while position < len(script):
            word = word_pattern.match(script, position)
            if word is None:
                return None
            if head is None:
                head = word[0].lower() if cmd else word[0]
            position = word.end()
            end = position
            while position < len(script) and script[position] in " \t":
                position += 1
            if position == len(script) or _OPERATOR.match(script, position):
                break
            if position == end:
                return None
        if not head or not _SHELL_HEAD.fullmatch(head) or head in opaque or head.lower().removesuffix(".exe") in _SHELLS:
            return None
        heads.append(head)
        if position == len(script):
            return heads
        operator = _OPERATOR.match(script, position)
        if operator is None or operator[0] not in operators:
            return None
        position = operator.end()
        while position < len(script) and script[position] in " \t":
            position += 1
    return None


def command_rules(command: list[str]) -> dict[tuple, str]:
    argv = tuple(command)
    shell = Path(argv[0]).name if argv else ""
    windows_cmd = os.name == "nt" and shell.lower() in {"cmd", "cmd.exe"}
    bash = shell in {"bash", "bash.exe"}
    if len(argv) == 3 and ((windows_cmd and argv[1].lower() == "/c") or (bash and argv[1] == "-c")):
        heads = _shell_heads(argv[2].lstrip(" \t"), cmd=windows_cmd)
        if heads:
            return {("shell-prefix", argv[:2], head): f"{head}（任意参数）" for head in heads}
    if argv and shell.lower().removesuffix(".exe") not in _SHELLS:
        return {("argv-prefix", argv[0]): f"{argv[0]}（任意参数）"}
    return {("argv", argv): "完整命令与参数"}
