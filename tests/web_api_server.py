"""浏览器集成测试使用的本地 API 服务，执行真实图与 SQLite 持久化。"""

import json
import os
import shutil
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult

from apps.api.main import create_app
import apps.api.runtime as runtime_module
import liteharness.memory_service as memory_module
from tests.memory_fakes import FakeMem0


class BrowserTestModel(BaseChatModel):
    selected_model: str = "deepseek-flash"
    selected_provider: str = "deepseek"
    selected_thinking: str = "auto"
    bound_tools: frozenset[str] = frozenset()
    @property
    def _llm_type(self) -> str:
        return "browser-test"

    def bind_tools(self, tools, **kwargs):
        return self.model_copy(update={"bound_tools": frozenset(item.name for item in tools)})

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        if "请压缩下列历史资料" in messages[0].text:
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content="用户正在验证上下文管理。已完成前两轮对话，保留原始记录，继续当前任务。"))])
        raise AssertionError("浏览器测试必须使用流式模型调用")

    def _stream(self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs) -> Iterator[ChatGenerationChunk]:
        user = next(message for message in reversed(messages) if isinstance(message, HumanMessage))
        if user.text in {"验证命令审批 A", "验证命令审批 B"}:
            marker = "approval-" + user.text[-1]
            if isinstance(messages[-1], ToolMessage):
                if messages[-1].status == "error":
                    output = "命令未获授权"
                else:
                    result = json.loads(messages[-1].text)
                    assert result["returncode"] == 0 and result["stdout"].strip() == marker
                    output = "命令执行成功"
                yield ChatGenerationChunk(message=AIMessageChunk(content=output))
            else:
                yield ChatGenerationChunk(message=AIMessageChunk(content="", tool_call_chunks=[{
                    "name": "run_command", "args": json.dumps({"command": ["python", "-c", f"print({marker!r})"]}),
                    "id": f"command-{user.id}", "index": 0,
                }]))
            return
        prefix = "验证前缀审批 "
        if user.text.startswith(prefix):
            shell, scenario = user.text.removeprefix(prefix).split()
            commands = {
                "short": "git status --short",
                "branch": "git rev-parse --is-inside-work-tree",
                "compound": "git status --branch && echo extra",
                "reordered": "echo extra-edited && git status --short",
                "opaque": "git status --short > fallback-a.txt",
                "opaque-change": "git status --short > fallback-b.txt",
            }
            if isinstance(messages[-1], ToolMessage):
                output = "命令未获授权"
                if messages[-1].status == "success":
                    result = json.loads(messages[-1].text)
                    assert result["returncode"] == 0, result
                    if scenario in {"compound", "reordered"}:
                        assert "extra" in result["stdout"]
                    output = "前缀测试执行成功"
                yield ChatGenerationChunk(message=AIMessageChunk(content=output))
                return
            worktree = Path(directory.name, "workspace", "approval-prefix")
            worktree.mkdir(exist_ok=True)
            git = shutil.which("git")
            assert git, "Git is required for command approval browser tests"
            if not (worktree / ".git").exists():
                subprocess.run([git, "init", "--quiet", str(worktree)], check=True)
            if shell == "bash":
                bash = str(Path(git).parents[1] / "bin" / "bash.exe") if os.name == "nt" else "bash"
                argv = [bash, "-c", commands[scenario]]
            elif shell == "cmd":
                argv = ["cmd", "/c", commands[scenario]]
            else:
                argv = commands[scenario].split()
            yield ChatGenerationChunk(message=AIMessageChunk(content="", tool_call_chunks=[{
                "name": "run_command", "args": json.dumps({"command": argv, "cwd": "approval-prefix"}),
                "id": f"command-{user.id}", "index": 0,
            }]))
            return
        if user.text in {"新建授权文件 A", "新建授权文件 B"}:
            if isinstance(messages[-1], ToolMessage):
                output = "文件已写入" if messages[-1].status == "success" else "写入未获批准"
                yield ChatGenerationChunk(message=AIMessageChunk(content=output))
            else:
                target = Path(directory.name) / "conversation-approval-output"
                target.mkdir(exist_ok=True)
                yield ChatGenerationChunk(message=AIMessageChunk(content="", tool_call_chunks=[{
                    "name": "write_file", "args": json.dumps({
                        "folder": str(target), "path": user.text[-1] + ".txt", "content": "approved",
                    }), "id": f"approval-{user.id}", "index": 0,
                }]))
            return
        if user.text in {"验证子任务写入审批", "写入外部测试文件", "验证完全权限", "完全权限外部写入"}:
            child = user.text in {"写入外部测试文件", "完全权限外部写入"}
            full_access = user.text in {"验证完全权限", "完全权限外部写入"}
            target = Path(directory.name) / "approval-output"
            target.mkdir(exist_ok=True)
            filename = "full.txt" if full_access else "check.txt"
            if child and full_access and isinstance(messages[-1], ToolMessage) and messages[-1].name == "write_file":
                assert messages[-1].status == "success"
                yield ChatGenerationChunk(message=AIMessageChunk(content="", tool_call_chunks=[{
                    "name": "run_command", "args": json.dumps({"cwd": str(target), "command": [
                        "python", "-c", "from pathlib import Path; print(Path('full.txt').read_text())",
                    ]}), "id": "full-access-command", "index": 0,
                }]))
                return
            if isinstance(messages[-1], ToolMessage):
                if child and full_access:
                    result = json.loads(messages[-1].text)
                    assert result["returncode"] == 0 and result["stdout"].strip() == "approved"
                    output = "完全权限写入并核对成功"
                elif child:
                    output = "文件已写入" if messages[-1].status == "success" else "写入未获批准"
                else:
                    output = json.loads(messages[-1].text)["tasks"][0]["answer"]
                yield ChatGenerationChunk(message=AIMessageChunk(content=output))
            else:
                name = "write_file" if child else "spawn_agent"
                args = ({"folder": str(target), "path": filename, "content": "approved"} if child else
                        {"task": "完全权限外部写入" if full_access else "写入外部测试文件"})
                yield ChatGenerationChunk(message=AIMessageChunk(content="", tool_call_chunks=[{
                    "name": name, "args": json.dumps(args), "id": name + "-approval", "index": 0,
                }]))
            return
        if user.text == "查找部署说明":
            assert {"write_file", "run_command", "read_skill", "search_library", "spawn_agent", "fork_agent"} <= self.bound_tools
            assert not any(message.text == "委派资料助手验证" for message in messages)
            if isinstance(messages[-1], ToolMessage):
                row = json.loads(messages[-1].text)[0]
                yield ChatGenerationChunk(message=AIMessageChunk(content=f"找到部署说明。 [资料](#source-{row['id']})"))
            else:
                yield ChatGenerationChunk(message=AIMessageChunk(content="", tool_call_chunks=[{
                    "name": "search_library", "args": '{"query":"部署口令"}', "id": "child-library", "index": 0,
                }]))
            return
        nested = {"开始验证嵌套": ("fork_agent", "验证分支历史"), "验证分支历史": ("spawn_agent", "验证第三层"),
                  "验证第三层": ("spawn_agent", "禁止执行第四层")}
        if user.text in nested:
            completed = any(message.text == "用于 Fork 的已完成历史" for message in messages)
            assert completed == (user.text != "验证第三层")
            if user.text == "验证分支历史":
                assert not any(message.text == "开始验证嵌套" for message in messages)
            if isinstance(messages[-1], ToolMessage):
                if user.text == "验证第三层":
                    assert "最多三层" in messages[-1].text
                    output = "已拒绝创建第四层"
                else:
                    output = json.loads(messages[-1].text)["tasks"][0]["answer"]
                yield ChatGenerationChunk(message=AIMessageChunk(content=output))
            else:
                name, task = nested[user.text]
                yield ChatGenerationChunk(message=AIMessageChunk(content="", tool_call_chunks=[{
                    "name": name, "args": json.dumps({"task": task}), "id": name + user.text, "index": 0,
                }]))
            return
        if user.text == "委派资料助手验证":
            if isinstance(messages[-1], ToolMessage):
                result = json.loads(messages[-1].text)["tasks"][0]
                yield ChatGenerationChunk(message=AIMessageChunk(content="委派结果：" + result["answer"]))
            else:
                yield ChatGenerationChunk(message=AIMessageChunk(content="", tool_call_chunks=[{
                    "name": "delegate_task", "args": '{"tasks":["查找部署说明"]}', "id": "browser-delegate", "index": 0,
                }]))
            return
        if user.text == "请查资料库中的部署口令":
            if isinstance(messages[-1], ToolMessage):
                hits = json.loads(messages[-1].text)
                source = hits[0]
                content = f"{source['text']} [资料 1](#source-{source['id']}) [虚构出处](#source-missing)"
                yield ChatGenerationChunk(message=AIMessageChunk(content=content))
            elif "search_library" in self.bound_tools:
                yield ChatGenerationChunk(message=AIMessageChunk(content="", tool_call_chunks=[{
                    "name": "search_library", "args": '{"query":"部署口令"}', "id": "browser-library", "index": 0,
                }]))
            else:
                yield ChatGenerationChunk(message=AIMessageChunk(content="当前对话未开启资料库。"))
            return
        if "propose_memory" in self.bound_tools and user.text == "我平时习惯使用 PostgreSQL 数据库。" and not isinstance(messages[-1], ToolMessage):
            args = {"evidence": "习惯使用 PostgreSQL 数据库", "scope": "global", "category": "fact"}
            yield ChatGenerationChunk(message=AIMessageChunk(content="", tool_call_chunks=[{
                "name": "propose_memory", "args": json.dumps(args, ensure_ascii=False), "id": "browser-memory", "index": 0,
            }]))
            return
        if "save_memory" in self.bound_tools and user.text == "请记住：代码示例优先用 Python。" and not isinstance(messages[-1], ToolMessage):
            args = {"key": "example_language", "content": "代码示例优先用 Python", "evidence": user.text,
                    "scope": "global", "category": "preference"}
            yield ChatGenerationChunk(message=AIMessageChunk(content="", tool_call_chunks=[{
                "name": "save_memory", "args": json.dumps(args, ensure_ascii=False), "id": "browser-explicit-memory", "index": 0,
            }]))
            return
        if user.text in ("任务进度验证", "任务进度停止验证"):
            history = messages[messages.index(user) + 1:]
            completed = [item for item in history if isinstance(item, ToolMessage) and item.name == "update_task_plan"]
            if not completed or (len(completed) == 1 and user.text == "任务进度验证"):
                done = bool(completed)
                steps = [{"id": "research", "title": "查阅资料", "status": "done" if done else "running"},
                         {"id": "verify", "title": "保存并检查示例", "status": "done" if done else "pending"}]
                yield ChatGenerationChunk(message=AIMessageChunk(content="我会先整理任务步骤。" if not done else "", tool_call_chunks=[{
                    "name": "update_task_plan", "args": json.dumps({"steps": steps}), "id": f"plan-{len(completed)}", "index": 0,
                }], additional_kwargs={"reasoning_content": "核对完成步骤。" if done else "整理初始步骤。"}))
                return
            if user.text == "任务进度停止验证":
                for _ in range(100):
                    time.sleep(.05)
                    yield ChatGenerationChunk(message=AIMessageChunk(content="", additional_kwargs={"reasoning_content": "正在检查。"}))
            yield ChatGenerationChunk(message=AIMessageChunk(
                content="任务步骤已处理。", additional_kwargs={"reasoning_content": "整理最终回复。"},
            ))
            return
        if user.text == "长命令输出":
            if isinstance(messages[-1], ToolMessage):
                reply = "命令执行完成。\n\n```text\nstdout\n```\n\n| 输出 |\n| --- |\n| 正常 |\n\n"
                reply += "这里是用于验证聊天区滚动的正文。\n\n" * 25
                yield ChatGenerationChunk(message=AIMessageChunk(content=reply))
            else:
                args = {"command": ["python", "-c", "print('Test command output for scrolling.\\n' * 140)"]}
                yield ChatGenerationChunk(message=AIMessageChunk(content="", tool_call_chunks=[{
                    "name": "run_command", "args": json.dumps(args), "id": "browser-command", "index": 0,
                }]))
            return
        if user.text == "长思考":
            yield ChatGenerationChunk(message=AIMessageChunk(
                content="", additional_kwargs={"reasoning_content": "核对任务细节。\n" * 60},
            ))
            reply = "分析完成。\n\n" + "这里是用于验证聊天区滚动的正文。\n\n" * 25
            yield ChatGenerationChunk(message=AIMessageChunk(content=reply))
            return
        if "长回复" in user.text:
            for index in range(75):
                time.sleep(0.05)
                yield ChatGenerationChunk(message=AIMessageChunk(content=f"第 {index + 1} 段。这里是用于验证长对话阅读和滚动位置的正文内容。\n\n"))
            return
        if "停止" in user.text:
            for _ in range(100):
                time.sleep(0.05)
                yield ChatGenerationChunk(message=AIMessageChunk(content="", additional_kwargs={"reasoning_content": "正在分析。"}))
        if "工具" in user.text and not isinstance(messages[-1], ToolMessage):
            yield ChatGenerationChunk(message=AIMessageChunk(content="", tool_call_chunks=[{
                "name": "add_numbers", "args": '{"a":123,"b":456}', "id": "browser-sum", "index": 0,
            }]))
            return
        reply = "计算结果是 **579**。" if "工具" in user.text else "已收到图片。" if isinstance(user.content, list) and any(isinstance(block, dict) and block.get("type") == "image_url" for block in user.content) else f"已收到，{user.text}"
        if "格式测试" in user.text:
            reply = "下面是一段代码。\n\n```python\nprint('hello')\n```\n\n| 项目 | 结果 |\n| --- | --- |\n| 状态 | 通过 |\n\n[查看文档](https://example.com/docs)"
        if "模型选择验证" in user.text:
            reply = f"已选 {self.selected_provider} / {self.selected_model} / {self.selected_thinking}"
        yield ChatGenerationChunk(message=AIMessageChunk(content="", additional_kwargs={"reasoning_content": "确认任务内容。"}))
        for text in reply:
            time.sleep(0.005)
            yield ChatGenerationChunk(message=AIMessageChunk(content=text))
        yield ChatGenerationChunk(message=AIMessageChunk(content="", usage_metadata={
            "input_tokens": 1000, "output_tokens": 20, "total_tokens": 1020,
            "input_token_details": {"cache_read": 640},
        }))


directory = TemporaryDirectory(prefix="liteharness-web-test-")
Path(directory.name, ".env").write_text(
    "MODEL_PROVIDER=deepseek\nMODEL_API_KEY=browser-test\nOPENAI_API_KEY=browser-openai\nDASHSCOPE_API_KEY=browser-dashscope\n",
    encoding="utf-8",
)
templates = Path(directory.name, "commands")
templates.mkdir()
(templates / "review.md").write_text("---\ndescription: 检查指定内容\nparameters: [topic]\n---\n检查 {{topic}}", encoding="utf-8")
# 只在浏览器测试服务中替代模型工厂，完整走选择校验和真实图执行，不访问外部 API。
runtime_module.create_model_from_settings = lambda settings, **kwargs: BrowserTestModel(
    selected_model=settings.model_name, selected_provider=settings.provider, selected_thinking=settings.thinking,
)
memory_module.create_backend = FakeMem0
app = create_app(Path(directory.name), model=BrowserTestModel())
