import argparse
import json
import uuid
import logging
import sqlite3
import sys
import time
from threading import Event
from contextlib import closing
from pathlib import Path

import httpx
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage, messages_to_dict
from langgraph.errors import GraphRecursionError
from langgraph.graph.state import CompiledStateGraph
from openai import APIConnectionError, APIError, APIStatusError

from liteharness.api_logger import LLMApiLogger
from liteharness.config import DEFAULT_AGENT_MAX_STEPS, ConfigError, load_api_log_sse, load_model_max_concurrent_requests
from liteharness.commands import CommandCatalog
from liteharness.graph import RunCancelled, create_agent_graph
from liteharness.model import create_model
from liteharness.messages import thinking_text
from liteharness.prompts import create_system_message, merge_system_messages
from liteharness.runtime_environment import describe_environment
from liteharness.tools import InteractiveTools, get_tools
from liteharness.memory import create_memory_tools
from liteharness.memory_remote import RemoteMemoryService
from liteharness.skills import SkillCatalog
from liteharness.progress import TaskPlan
from liteharness.model_calls import ModelCallRunner
from liteharness.subagents import CHILD_TIMEOUT_SECONDS, DelegationBudget, completed_history, delegation_tools, result_sources
from liteharness.mcp_client import MCPRegistry
from liteharness.projects import DEFAULT_PROJECT_ID, DEFAULT_PROJECT_NAME
from liteharness.context import externalize_tools, hide_previous_searches, inject_core_memory, inject_project, summarize_messages, usage_report
from liteharness.tools.filesystem import write_text


logger = logging.getLogger("liteharness.cli")


def hold_partial_marker(text: str, marker: str) -> str:
    """暂缓显示可能在下个片段才完整出现的标签。"""
    for size in range(len(marker) - 1, 0, -1):
        if text.endswith(marker[:size]):
            return text[:-size]
    return text


def visible_reply(text: str, *, complete: bool = False) -> str:
    text = text.strip()
    before, marker, after = text.partition("<response>")
    if not marker:
        if complete:
            return text
        return hold_partial_marker(text, "<response>").removesuffix("\\").rstrip()

    prefix = before.rstrip().removesuffix("\\").rstrip()
    answer = after.lstrip()
    if prefix and answer.startswith(prefix):
        answer = answer.removesuffix("</response>")
        return (answer if complete else hold_partial_marker(answer, "</response>")).rstrip()
    if not complete and prefix and prefix.startswith(answer):
        # 等到能判断标签后面是重复的开头，还是正常正文。
        return prefix
    return text


class ReplyPrinter:
    """显示一次模型调用的流式思考和回答。"""

    def __init__(self) -> None:
        self.raw_text = ""
        self.displayed = ""
        self.started = False
        self.thinking_open = False
        self.received_chunk = False

    def start_output(self) -> None:
        if not self.started:
            print("助手：", end="", flush=True)
            self.started = True

    def close_thinking(self) -> None:
        if self.thinking_open:
            print("\n</thinking>\n", end="", flush=True)
            self.thinking_open = False

    def show(self, reply: str) -> None:
        suffix = reply[len(self.displayed):]
        if suffix:
            self.close_thinking()
            self.start_output()
            print(suffix, end="", flush=True)
            self.displayed = reply

    def feed(self, chunk: BaseMessage) -> None:
        self.received_chunk = True
        reasoning = thinking_text(chunk)
        if reasoning:
            self.start_output()
            if not self.thinking_open:
                if self.displayed:
                    print(flush=True)
                print("<thinking>\n", end="", flush=True)
                self.thinking_open = True
            print(reasoning, end="", flush=True)
        if chunk.text:
            self.raw_text += chunk.text
            self.show(visible_reply(self.raw_text))

    def finish(self) -> str:
        reply = visible_reply(self.raw_text, complete=True)
        self.show(reply)
        self.close()
        return reply

    def close(self) -> None:
        if self.thinking_open:
            self.close_thinking()
        elif self.started:
            print(flush=True)
        self.started = False


def stream_reply(model: BaseChatModel, messages: list[BaseMessage]) -> str:
    printer = ReplyPrinter()
    try:
        for chunk in model.stream(merge_system_messages(messages)):
            printer.feed(chunk)
        return printer.finish()
    finally:
        printer.close()


def stream_agent_reply(
    agent: CompiledStateGraph, messages: list[BaseMessage], max_steps: int
) -> list[BaseMessage]:
    """显示消息和节点事件，执行成功后返回完整的新消息。"""
    printer = ReplyPrinter()
    new_messages: list[BaseMessage] = []
    try:
        for mode, data in agent.stream(
            {"messages": messages},
            config={"recursion_limit": max_steps},
            stream_mode=["messages", "updates"],
        ):
            if mode == "messages":
                chunk, metadata = data
                if metadata.get("langgraph_node") == "model":
                    printer.feed(chunk)
                continue
            for node, update in data.items():
                if not isinstance(update, dict):
                    continue
                logger.info("节点完成 %s", node)
                for message in update.get("messages", []):
                    new_messages.append(message)
                    if isinstance(message, AIMessage):
                        if not printer.received_chunk:
                            printer.feed(message)
                        printer.finish()
                        printer = ReplyPrinter()
                        print("[节点] model 完成", flush=True)
                        for call in message.tool_calls:
                            args = json.dumps(call["args"], ensure_ascii=False)
                            print(f"[工具调用] {call['name']} ({call['id']}) 参数 {args}", flush=True)
                            logger.info("工具调用 %s %s %s", call["name"], call["id"], args)
                    elif isinstance(message, ToolMessage):
                        status = "失败" if message.status == "error" else "完成"
                        print(f"[工具结果] {message.name} ({message.tool_call_id}) {status} {message.content}", flush=True)
                        logger.info("工具结果 %s %s %s %s", message.name, message.tool_call_id, status, message.content)
        return new_messages
    finally:
        printer.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="LiteHarness 命令行 Agent")
    parser.add_argument(
        "--max-steps", type=int, default=DEFAULT_AGENT_MAX_STEPS, help="每轮图执行步数上限，默认 %(default)s"
    )
    parser.add_argument("--workspace", type=Path, help="文件与命令工具的默认工作目录，默认使用仓库下的 workspace")
    parser.add_argument("--project-id", help="关联已创建项目的 ID，使用该项目的文件夹与记忆；省略时使用默认工作目录")
    args = parser.parse_args()
    if args.max_steps < 1:
        parser.error("--max-steps 必须大于 0")
    root = Path(__file__).resolve().parents[2]
    env_file = root / ".env"
    try:
        api_log = LLMApiLogger(root / "api_logs", log_sse=load_api_log_sse(env_file))
        app_logger = logging.getLogger("liteharness")
        app_logger.setLevel(logging.INFO)
        with closing(logging.FileHandler(api_log.directory / "agent.log", encoding="utf-8")) as handler:
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
            app_logger.addHandler(handler)
            try:
                with api_log.create_client() as http_client:
                    model = create_model(env_file, http_client=http_client)
                    return chat(
                        model, max_steps=args.max_steps,
                        workspace=args.workspace or root / "workspace", env_file=env_file, project_id=args.project_id,
                    )
            finally:
                app_logger.removeHandler(handler)
    except (ConfigError, OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1


def chat(
    model: BaseChatModel,
    *,
    max_steps: int = DEFAULT_AGENT_MAX_STEPS,
    workspace: Path | None = None,
    env_file: Path = Path(".env"),
    project_id: str | None = None,
) -> int:
    project_id = project_id or DEFAULT_PROJECT_ID
    project = {"id": DEFAULT_PROJECT_ID, "name": DEFAULT_PROJECT_NAME, "folders": []}
    if project_id != DEFAULT_PROJECT_ID:
        # 只读查询项目，不初始化 API ThreadStore，避免干扰 Web 的运行状态。
        path = env_file.resolve().parent / "data" / "threads.sqlite"
        try:
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
                connection.row_factory = sqlite3.Row
                row = connection.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
                project = dict(row) if row else None
                if project is not None:
                    project["folders"] = json.loads(project.get("folders_json") or "[]")
        except sqlite3.Error as error:
            raise ValueError("无法读取项目，请先在 Web 中创建项目。") from error
        if project is None:
            raise ValueError("项目不存在，请检查 --project-id。")
    directory = (workspace if workspace is not None else Path.cwd() / "workspace").resolve()
    folders = project["folders"] if project and project["folders"] else [str((env_file.resolve().parent / "project-workspaces" / project_id).resolve())] if project_id != DEFAULT_PROJECT_ID else [str(directory)]
    if project and project["folders"]:
        if any(not Path(folder).is_dir() for folder in folders):
            raise ValueError("项目文件夹不存在，请检查项目设置。")
    else:
        Path(folders[0]).mkdir(parents=True, exist_ok=True)
    directory = Path(folders[0])
    tools = get_tools(directory, env_file=env_file, folders=folders)
    skills = SkillCatalog(env_file.resolve().parent / "skills")
    mcp = MCPRegistry(env_file.resolve().parent / "mcp.json")
    tools.append(skills.tool())
    memory = RemoteMemoryService(env_file.resolve().parent)
    environment = describe_environment(directory)
    system_message = create_system_message(directory, environment)
    def prepare_messages(values, core):
        return inject_core_memory(skills.inject(inject_project(values, project, folders=folders)), core)
    messages: list[BaseMessage] = [system_message]
    commands_dir = env_file.resolve().parent / "commands"
    parallelism = load_model_max_concurrent_requests(env_file)
    session_id = uuid.uuid4().hex

    def show_plan(steps):
        labels = {"pending": "待处理", "running": "进行中", "done": "已完成", "failed": "未完成"}
        print("\n[任务进度]\n" + "\n".join(
            f"{index + 1}. [{labels[step['status']]}] {step['title']}" for index, step in enumerate(steps)), flush=True)

    def run_turn(history, message, runner, stopped, budget, *, identifier, layer=1, authorization=None):
        plan = TaskPlan(show_plan)
        run_id = "cli_" + uuid.uuid4().hex
        memory_enabled = memory.enabled()
        core = memory.core_snapshot(project_id=project_id) if memory_enabled else ""
        authorization = message.text if authorization is None else authorization
        memory_tools = create_memory_tools(memory, authorization, project_id=project_id,
            run_id=run_id, message_id=run_id, enabled=memory_enabled)
        successful = False

        def execute_child(mode, task, child_layer):
            child_id = uuid.uuid4().hex
            seed = completed_history(history) if mode == "fork" else [system_message]
            output = []
            status = "failed"
            deadline = time.monotonic() + CHILD_TIMEOUT_SECONDS
            try:
                output = run_turn(seed, task, runner, lambda: stopped() or time.monotonic() >= deadline,
                                  budget, identifier=child_id, layer=child_layer,
                                  authorization=authorization)
                answer = output[-1].text[:4000] if output and isinstance(output[-1], AIMessage) else ""
                if not answer:
                    return {"status": "failed", "child_session_id": child_id, "error": "子 Agent 未返回正文。"}
                status = "complete"
                return {"status": status, "child_session_id": child_id, "answer": answer,
                        "sources": result_sources(output, answer)}
            except RunCancelled:
                status = "cancelled" if stopped() else "timeout"
                return {"status": status, "child_session_id": child_id}
            except Exception as error:
                return {"status": status, "child_session_id": child_id, "error": str(error)}
            finally:
                write_text(directory / ".history" / "agents" / f"{child_id}.json",
                    json.dumps({"id": child_id, "parent_id": identifier, "root_id": session_id,
                                "mode": mode, "layer": child_layer, "status": status,
                                "messages": messages_to_dict([*seed, task, *output])}, ensure_ascii=False))

        delegates = delegation_tools(execute_child, layer=layer, budget=budget, parallelism=runner.max_calls,
            should_stop=stopped, publish=lambda _, items: print("[子任务] " + " · ".join(
                f"{item['task']} [{item['status']}]" for item in items), flush=True))
        try:
            with closing(InteractiveTools(env_file, stopped)) as interactive:
                agent = create_agent_graph(model, [*tools, *interactive.tools(), *mcp.tools(stopped), plan.tool(), *memory_tools, *delegates],
                    should_stop=stopped, model_calls=runner, wait_for_model_slot=layer > 1,
                    prepare_messages=lambda values: interactive.prepare(
                        prepare_messages(hide_previous_searches(values, {"search_memory"}), core)),
                    process_tools=lambda values: externalize_tools(values, directory / ".tool-results"))
                initial = [*history, message]
                if layer == 1:
                    output = stream_agent_reply(agent, initial, max_steps)
                else:
                    output = agent.invoke({"messages": initial}, {"recursion_limit": max_steps})["messages"][len(initial):]
                successful = bool(output and isinstance(output[-1], AIMessage) and output[-1].text)
                return output
        finally:
            plan.finish()
            if memory_enabled:
                memory.finish_run(run_id, successful=successful)

    print("LiteHarness Agent。输入 /help 查看命令。")
    print(environment, flush=True)
    logger.info("%s", environment)
    for server in mcp.catalog():
        print(f"[MCP] {server['id']}: {server['status']}", flush=True)

    while True:
        try:
            user_input = input("\n你：").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0

        if not user_input:
            continue
        command_name = None
        if user_input.startswith("/"):
            catalog = CommandCatalog(commands_dir)
            try:
                resolved = catalog.resolve(user_input, "cli")
                if resolved["kind"] == "unknown":
                    confirm = input(f"未知命令 /{resolved['name']}。输入 /help 查看命令。按原文发送？[y/N] ")
                    if confirm.strip().lower() != "y":
                        continue
                elif resolved["kind"] == "builtin":
                    command_name = resolved["name"]
                elif resolved["kind"] == "prompt":
                    user_input = resolved["text"]
            except ValueError as error:
                print(error, file=sys.stderr)
                continue
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
        if command_name == "help":
            print("\n".join(f"{item['usage']}  {item['description']}" for item in catalog.list("cli")))
            continue
        if command_name == "exit":
            return 0
        if command_name == "new":
            messages = [system_message]
            session_id = uuid.uuid4().hex
            print("已开始新对话。")
            continue

        if command_name == "memories":
            try:
                memory_project = None if project_id == DEFAULT_PROJECT_ID else project_id
                print(json.dumps(memory.search(project_id=memory_project, include_global=True), ensure_ascii=False, indent=2))
            except RuntimeError as error:
                print(str(error), file=sys.stderr)
            continue
        if command_name == "context":
            history = hide_previous_searches(messages, {"search_memory"}, include_current=True)
            core = memory.core_snapshot(project_id=project_id)
            estimate_tools = [*tools, *mcp.tools(), TaskPlan().tool(), *create_memory_tools(memory, "", project_id=project_id),
                              *delegation_tools()]
            print(json.dumps(usage_report(prepare_messages(history, core), estimate_tools), ensure_ascii=False, indent=2))
            continue
        if command_name == "compact":
            print("正在压缩上下文…", flush=True)
            try:
                summary, tail = summarize_messages(messages, model.invoke)
                archive_path = directory / ".history" / f"{uuid.uuid4().hex}.json"
                write_text(archive_path, json.dumps(messages_to_dict(messages), ensure_ascii=False, indent=2))
            except (ValueError, APIError, OSError) as error:
                print(f"无法压缩上下文：{error}", file=sys.stderr)
                continue
            except KeyboardInterrupt:
                print("\n已停止压缩，原上下文保留。")
                continue
            messages = [system_message, summary, *tail]
            print(f"已应用摘要，原上下文保存在 {archive_path}。")
            continue

        user_message = HumanMessage(content=user_input)
        try:
            with closing(ModelCallRunner(parallelism)) as runner:
                stop = Event()
                try:
                    new_messages = run_turn(messages, user_message, runner, stop.is_set, DelegationBudget(), identifier=session_id)
                except KeyboardInterrupt:
                    stop.set()
                    raise
        except GraphRecursionError:
            logger.warning("本轮达到执行步数上限 %s", max_steps)
            print(f"已达到本轮执行步数上限 {max_steps}，本轮停止，可继续输入新任务。", file=sys.stderr)
            continue
        except (APIConnectionError, httpx.TransportError):
            print("无法连接模型服务或请求超时，请检查网络和接口地址。", file=sys.stderr)
            continue
        except APIStatusError as error:
            print(
                f"模型服务返回 HTTP {error.status_code}，请检查模型配置或服务状态。",
                file=sys.stderr,
            )
            continue
        except APIError:
            print("调用模型失败，请检查模型服务状态。", file=sys.stderr)
            continue
        except KeyboardInterrupt:
            print()
            return 0
        if not new_messages or not isinstance(new_messages[-1], AIMessage) or not new_messages[-1].text:
            print("模型未返回正文，请重试。", file=sys.stderr)
            continue

        messages.extend([user_message, *new_messages])


if __name__ == "__main__":
    raise SystemExit(main())
