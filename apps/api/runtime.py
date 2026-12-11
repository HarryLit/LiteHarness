import json
import logging
import queue
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field
from contextlib import ExitStack, contextmanager
from pathlib import Path

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage, RemoveMessage
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.errors import GraphRecursionError
from openai import APIStatusError

from apps.api.storage import ThreadStore, now
from apps.api.attachments import AttachmentStore
from apps.api.model_selection import ModelChoice, ModelRegistry
from apps.api.usage_ledger import UsageLedger
from apps.api.history import HistoryStore, prune_checkpoints
from liteharness.memory import create_memory_tools
from liteharness.memory_service import MemoryService
from liteharness.knowledge.library import DocumentLibrary
from liteharness.embedding import EmbeddingConfig
from liteharness.knowledge.tool import delegated_library_tool, library_search_tool
from liteharness.projects import DEFAULT_PROJECT_ID
from liteharness.context import externalize_tools, hide_previous_searches, inject_core_memory, inject_project, summarize_messages, usage_report, request_usage
from liteharness.context_limits import context_steps, output_steps
from liteharness.api_logger import LLMApiLogger
from liteharness.config import ConfigError, load_api_log_sse, load_model_max_concurrent_requests
from liteharness.graph import RunCancelled, create_agent_graph
from liteharness.messages import thinking_text
from liteharness.model_calls import ModelCallRunner
from liteharness.model import create_model, create_model_from_settings
from liteharness.prompts import create_system_message
from liteharness.tools import get_tools
from liteharness.tools.filesystem import create_file_tools
from liteharness.tools.command import create_command_tool
from liteharness.tools.location import create_location_tool
from liteharness.skills import SkillCatalog
from liteharness.progress import TaskPlan
from liteharness.subagents import delegation_tool
from liteharness.mcp_client import MCPRegistry


logger = logging.getLogger(__name__)


def serialize_message(message: BaseMessage, calls: dict | None = None) -> dict:
    compact = message.response_metadata.get("compact_record")
    if message.type == "system" and compact:
        return {"id": compact["id"], "role": "compact", "content": message.text,
                "created_at": compact["created_at"], "thinking": "", "images": [], "status": "complete"}
    result = {
        "id": message.id,
        "role": {"human": "user", "ai": "assistant"}.get(message.type, message.type),
        "content": message.text,
        "thinking": thinking_text(message),
        "images": [],
        "status": message.response_metadata.get("run_status", "complete"),
    }
    if isinstance(message, HumanMessage) and isinstance(message.content, list):
        result["images"] = [
            block["image_url"]["url"] for block in message.content
            if isinstance(block, dict) and block.get("type") == "image_url"
        ]
    if isinstance(message, ToolMessage):
        call = (calls or {}).get(message.tool_call_id, {})
        result.update({
            "id": message.id or f"tool-{message.tool_call_id}", "name": message.name,
            "args": call.get("args", {}), "status": message.status,
        })
    if isinstance(message, AIMessage) and not message.response_metadata.get("run_status"):
        result["request_usage"] = request_usage(message)
    return result


@dataclass
class Run:
    thread_id: str
    model: BaseChatModel
    choice: ModelChoice
    project_id: str | None = None
    folders: list[str] = field(default_factory=list)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    stop: threading.Event = field(default_factory=threading.Event)
    events: queue.Queue = field(default_factory=queue.Queue)
    worker: threading.Thread | None = None
    started_monotonic: float = field(default_factory=time.monotonic)
    client_ip: str | None = field(default=None, repr=False)
    local_client: bool = False

    def emit(self, kind: str, **data) -> None:
        self.events.put({"type": kind, **data})


class StopCallback(BaseCallbackHandler):
    raise_error = True

    def __init__(self, stop: threading.Event) -> None:
        self.stop = stop

    def on_llm_new_token(self, token: str, **kwargs) -> None:
        if self.stop.is_set():
            raise RunCancelled()


class AgentRuntime:
    def __init__(self, root: Path, model: BaseChatModel | None = None) -> None:
        self.root = root
        self.workspace = root / "workspace"
        self.tools = get_tools(self.workspace, env_file=root / ".env")
        self.skills = SkillCatalog(root / "skills")
        self.mcp = MCPRegistry(root / "mcp.json")
        self.tools.append(self.skills.tool())
        self.system_message = create_system_message(self.workspace)
        (root / "data").mkdir(parents=True, exist_ok=True)
        self.resources = ExitStack()
        try:
            self.attachments = AttachmentStore(root / "data" / "attachments")
            self.model_calls = ModelCallRunner(load_model_max_concurrent_requests(root / ".env"))
            self.store = ThreadStore(root / "data" / "threads.sqlite")
            self.resources.callback(self.store.close)
            self.archive = HistoryStore(root / "data" / "history.sqlite")
            self.resources.callback(self.archive.close)
            self.usage_ledger = UsageLedger(root / "data" / "model_requests.sqlite")
            self.resources.callback(self.usage_ledger.close)
            self.library_configuration_error = None
            try:
                embedding = EmbeddingConfig.load(root / ".env")
            except ConfigError as error:
                self.library_configuration_error = str(error)
                embedding = None
            except ValueError:
                self.library_configuration_error = "Embedding 配置有误，请检查 EMBEDDING_*。"
                embedding = None
            self.memory = MemoryService(root, embedding=embedding, embedding_error=self.library_configuration_error)
            self.resources.callback(self.memory.close)
            self.library = DocumentLibrary(root / "data", embedding)
            self.resources.callback(self.library.close)
            self.connection = sqlite3.connect(root / "data" / "checkpoints.sqlite", check_same_thread=False, timeout=30)
            self.resources.callback(self.connection.close)
            self.checkpointer = SqliteSaver(self.connection)
            # 同一个 saver 自带的锁保护全部 graph 的检查点读写。禁止绕过它访问连接。
            self.api_log = LLMApiLogger(root / "api_logs", log_sse=load_api_log_sse(root / ".env"))
            self.client = self.api_log.create_client()
            self.resources.callback(self.client.close)
            self.model = model if model is not None else create_model(root / ".env", http_client=self.client)
            self.registry = ModelRegistry(root / ".env", getattr(self.model, "model_name", "configured"))
            self.history_graph = create_agent_graph(self.model, self.tools, checkpointer=self.checkpointer)
            self.migrate_history()
            self.usage_ledger.migrate(self.archive)
            for thread in self.store.list():
                self.usage_ledger.ensure_session(thread["id"])
                if (thread["project_locked"] and not thread["workspace_folders"]) or (not thread["project_locked"] and self.archive.page(thread["id"], limit=1)["messages"]):
                    self.store.freeze_folders(thread["id"], self.project_folders(thread["project_id"]), lock=True)
        except BaseException:
            self.resources.close()
            raise
        self.runs: dict[str, Run] = {}
        self.lock = threading.Lock()
        self.maintenance: set[str] = set()
        self.previews: dict[str, dict] = {}

    def config(self, thread_id: str) -> dict:
        return {"configurable": {"thread_id": thread_id}, "recursion_limit": 40}

    def delete_thread(self, thread_id: str) -> str:
        with self.lock:
            thread = self.store.get(thread_id)
            if thread is None:
                return "missing"
            if thread["active_run_id"] or thread_id in self.maintenance:
                return "busy"
            self.maintenance.add(thread_id)
        try:
            self.checkpointer.delete_thread(thread_id)
            self.archive.delete_thread(thread_id)
            self.usage_ledger.delete(thread_id)
            self.store.delete(thread_id)
            with self.lock:
                self.previews.pop(thread_id, None)
            return "deleted"
        finally:
            with self.lock:
                self.maintenance.discard(thread_id)

    def archive_messages(self, thread_id: str, messages: list[BaseMessage], *, overwrite=False) -> None:
        calls = {
            call["id"]: call for message in messages if isinstance(message, AIMessage)
            for call in message.tool_calls
        }
        self.archive.append(thread_id, [serialize_message(message, calls) for message in messages
                                       if message.type != "system" or message.response_metadata.get("compact_record")], overwrite=overwrite)

    def migrate_history(self) -> None:
        for thread in self.store.list():
            identifier = thread["id"]
            if self.archive.migrated(identifier):
                continue
            config = self.config(identifier)
            snapshot = self.history_graph.get_state(config)
            messages = snapshot.values.get("messages", [])
            migrated = self.attachments.migrate(messages)
            self.archive_messages(identifier, migrated)
            if migrated != messages:
                self.history_graph.update_state(config, {"messages": migrated})
                # 旧内嵌图片所在的历史检查点也回收，仅留转换后的最新状态。
                prune_checkpoints(self.checkpointer, identifier, keep=1)
            else:
                prune_checkpoints(self.checkpointer, identifier)
            self.archive.mark_migrated(identifier)

    def history(self, thread_id: str) -> list[dict]:
        return self.add_runs(thread_id, self.archive.all(thread_id))

    def add_runs(self, thread_id, result):
        runs = self.store.runs_for_thread(thread_id)
        for item in result:
            if item["role"] == "user" and item["id"] in runs:
                item["run"] = runs[item["id"]]
        return result

    def history_page(self, thread_id, before=None, limit=50):
        page = self.archive.page(thread_id, before=before, limit=limit)
        page["messages"] = self.add_runs(thread_id, page["messages"])
        return page

    def project_folders(self, project_id, *, validate=False):
        project_id = project_id or DEFAULT_PROJECT_ID
        project = self.store.project(project_id) if project_id else None
        folders = project["folders"] if project and project["folders"] else [str((self.root / "project-workspaces" / project_id).resolve())] if project_id != DEFAULT_PROJECT_ID else [str(self.workspace.resolve())]
        for folder in folders:
            path = Path(folder)
            if project and project["folders"]:
                if validate and not path.is_dir():
                    raise ValueError(f"项目文件夹不存在或不可访问：{folder}")
            else:
                path.mkdir(parents=True, exist_ok=True)
        return folders

    def thread_folders(self, thread_id=None, project_id=None):
        thread = self.store.get(thread_id) if thread_id else None
        folders = (thread and thread["workspace_folders"]) or self.project_folders(thread["project_id"] if thread else project_id, validate=True)
        if any(not Path(folder).is_dir() for folder in folders):
            raise ValueError("会话文件夹不存在，请恢复文件夹后继续。")
        return folders

    def scoped_tools(self, folders, *, client_ip=None, local_client=False):
        local = [*create_file_tools(Path(folders[0]), folders), create_command_tool(Path(folders[0]), folders)]
        replacements = {tool.name: tool for tool in local}
        location = create_location_tool(client_ip, allow_egress_lookup=local_client)
        replacements[location.name] = location
        return [replacements.get(tool.name, tool) for tool in self.tools if tool.name != "run_wsl_command"]

    def prepare_context(self, messages, project_id, folders, core=""):
        project_id = project_id or DEFAULT_PROJECT_ID
        # Replace legacy/global environment on every request, including existing checkpoints.
        system = create_system_message(Path(folders[0]))
        values = [system, *(m for m in messages if m.id != "system")]
        project = self.store.project(project_id) if project_id else None
        return inject_core_memory(self.skills.inject(inject_project(values, project, folders=folders)), core)

    def context_usage(self, thread_id, choice=None, *, project_id=None):
        project_id = project_id or DEFAULT_PROJECT_ID
        if thread_id:
            project_id = self.store.get(thread_id)["project_id"]
        choice = choice or self.registry.default
        definition = self.registry.model_definition(choice)
        settings = self.archive.settings(choice.provider, choice.model, definition)
        messages = self.history_graph.get_state(self.config(thread_id)).values.get("messages", []) if thread_id else []
        if not messages:
            messages = [self.system_message]
        folders = self.thread_folders(thread_id, project_id)
        tools = [*self.scoped_tools(folders), *self.mcp.tools(), TaskPlan().tool(), *create_memory_tools(self.memory, "", project_id=project_id)]
        tools.extend([library_search_tool(self.library, project_id=project_id, projects=self.store.projects),
                      delegation_tool(self.model, tools, self.model_calls)])
        core = self.memory.core_snapshot(project_id=project_id)
        messages = hide_previous_searches(messages, {"search_library", "search_memory"}, include_current=True)
        result = usage_report(self.prepare_context(messages, project_id, folders, core), tools, **settings)
        result["project_id"] = project_id
        result["requests"] = self.archive.recent_usage(thread_id) if thread_id else []
        result["session_usage"] = self.usage_ledger.summary(thread_id)
        maximum = definition.get("context_window")
        result.update({"max_context_window": maximum, "max_output_tokens": definition.get("max_output_tokens"),
                       "context_window_steps": context_steps(maximum) if maximum else [],
                       "output_reserve_steps": output_steps(definition["max_output_tokens"]) if definition.get("max_output_tokens") else [],
                       "limits_source": definition.get("limits_source"), "limits_note": definition.get("limits_note")})
        return result

    @contextmanager
    def summary_maintenance(self, thread_id):
        with self.lock:
            thread = self.store.get(thread_id)
            if not thread or thread["active_run_id"] or thread_id in self.maintenance:
                raise ValueError("会话正在执行任务，请停止或等待完成后再摘要。")
            self.maintenance.add(thread_id)
        try:
            yield
        finally:
            with self.lock:
                self.maintenance.discard(thread_id)

    def build_summary(self, thread_id, choice, snapshot):
        model = self.selected_model(choice)
        messages = snapshot.values.get("messages", [])
        # 待执行节点来自已中断的检查点，只在应用摘要时保存修复记录。
        repairs = self.interruption_messages(
            messages, "上次执行中断，可以继续当前对话。", "interrupted",
        ) if snapshot.next else []
        settings = self.archive.settings(choice.provider, choice.model, self.registry.model_definition(choice))
        window = settings["context_window"]
        chunk_chars = min(24000, max(1000, (window - settings["output_reserve"] - 2000) if window else 24000))
        summary, tail = summarize_messages([*messages, *repairs], lambda values: self.model_calls.invoke(
            lambda: self.usage_ledger.invoke(lambda: model.invoke(values), thread_id=thread_id, purpose="summary", provider=choice.provider, model=choice.model, inputs=[m.model_dump(mode="json") for m in values]), lambda: False), chunk_chars=chunk_chars)
        return {"token": uuid.uuid4().hex, "checkpoint": snapshot.config,
                "summary": summary, "tail": tail, "repairs": repairs}

    def preview_summary(self, thread_id, choice=None):
        with self.summary_maintenance(thread_id):
            snapshot = self.history_graph.get_state(self.config(thread_id))
            preview = self.build_summary(thread_id, choice or self.registry.default, snapshot)
            with self.lock:
                self.previews[thread_id] = preview
            return {"token": preview["token"], "summary": preview["summary"].text,
                    "retained_messages": len(preview["tail"])}

    def apply_summary(self, thread_id, token):
        with self.summary_maintenance(thread_id):
            with self.lock:
                preview = self.previews.get(thread_id)
            snapshot = self.history_graph.get_state(self.config(thread_id))
            if not preview or preview["token"] != token or preview["checkpoint"] != snapshot.config:
                raise ValueError("摘要预览已过期，请重新生成。")
            return self.commit_summary(thread_id, snapshot, preview)

    def compact_summary(self, thread_id, choice):
        with self.summary_maintenance(thread_id):
            snapshot = self.history_graph.get_state(self.config(thread_id))
            return self.commit_summary(thread_id, snapshot, self.build_summary(thread_id, choice, snapshot))

    def commit_summary(self, thread_id, snapshot, preview):
        messages = snapshot.values.get("messages", [])
        summary = preview["summary"]
        self.archive_messages(thread_id, [*messages, *preview["repairs"]])
        summary.response_metadata["compact_record"] = {"id": f"compact-{preview['token']}", "created_at": now()}
        self.history_graph.update_state(self.config(thread_id), {"messages": [
            RemoveMessage(id=REMOVE_ALL_MESSAGES), self.system_message, summary, *preview["tail"]]}, as_node="model")
        self.archive_messages(thread_id, [summary])
        with self.lock:
            self.previews.pop(thread_id, None)
        prune_checkpoints(self.checkpointer, thread_id)
        return {"status": "applied", "record": serialize_message(summary)}

    def selected_model(self, choice: ModelChoice) -> BaseChatModel:
        settings = self.registry.settings(choice)
        if choice == self.registry.default:
            return self.model
        return create_model_from_settings(settings, http_client=self.client)

    def start(self, thread_id: str, message: HumanMessage, *, choice: ModelChoice | None = None,
              started_at: str | None = None, started_monotonic: float | None = None,
              client_ip: str | None = None, local_client: bool = False) -> Run | None:
        selected = choice or self.registry.default
        run = Run(thread_id, self.selected_model(selected), selected, client_ip=client_ip, local_client=local_client)
        if started_monotonic is not None:
            run.started_monotonic = started_monotonic
        message.id = message.id or uuid.uuid4().hex
        title = message.text.strip() or "图片对话"
        with self.lock:
            run.folders = self.thread_folders(thread_id)
            if thread_id in self.maintenance or not self.store.reserve(thread_id, run.id, title, message.id, started_at, folders=run.folders):
                return None
            run.project_id = self.store.run(run.id)["project_id"]
            self.previews.pop(thread_id, None)
        run.worker = threading.Thread(target=self.execute, args=(run, message), daemon=True)
        with self.lock:
            self.runs[run.id] = run
        try:
            run.worker.start()
        except RuntimeError:
            self.store.finish(thread_id, run.id, "failed", max(0, round((time.monotonic() - run.started_monotonic) * 1000)))
            with self.lock:
                self.runs.pop(run.id, None)
            raise
        return run

    def cancel(self, run_id: str) -> bool:
        with self.lock:
            run = self.runs.get(run_id)
        if run is None:
            return False
        run.stop.set()
        self.store.stopping(run.thread_id, run.id)
        return True

    @staticmethod
    def interruption_messages(messages: list[BaseMessage], reason: str, status: str) -> list[BaseMessage]:
        pending = {}
        for message in messages:
            if isinstance(message, AIMessage):
                pending.update({call["id"]: call for call in message.tool_calls})
            elif isinstance(message, ToolMessage):
                pending.pop(message.tool_call_id, None)
        additions: list[BaseMessage] = [
            ToolMessage(
                id=uuid.uuid4().hex, content="本次执行中断，工具结果未确认。", tool_call_id=identifier,
                name=call["name"], status="error",
            ) for identifier, call in pending.items()
        ]
        additions.append(AIMessage(id=uuid.uuid4().hex, content=reason, response_metadata={"run_status": status}))
        return additions

    def settle(self, graph, config: dict, reason: str, status: str) -> None:
        snapshot = graph.get_state(config)
        additions = self.interruption_messages(snapshot.values.get("messages", []), reason, status)
        graph.update_state(config, {"messages": additions}, as_node="model")

    def execute(self, run: Run, message: HumanMessage) -> None:
        def prepare(messages):
            messages = hide_previous_searches(messages, {"search_library", "search_memory"})
            values = self.prepare_context(messages, run.project_id, run.folders, core)
            return self.attachments.resolve(values)

        def publish_plan(steps):
            self.store.set_plan(run.id, steps)
            run.emit("progress", run_id=run.id, thread_id=run.thread_id, run=self.store.run(run.id))

        def record_call(call, values, purpose="chat"):
            return self.usage_ledger.invoke(call, thread_id=run.thread_id, run_id=run.id,
                purpose=purpose, provider=run.choice.provider, model=run.choice.model,
                inputs=[m.model_dump(mode="json") for m in values])

        def publish_delegation(call_id, items):
            run.emit("tool_progress", message_id=f"tool-{call_id}", text=json.dumps({"tasks": items}, ensure_ascii=False))

        plan = TaskPlan(publish_plan)

        def process_tools(messages):
            # 完整结果进历史归档，执行上下文只保留预览与文件位置。
            for completed in messages:
                completed.id = completed.id or uuid.uuid4().hex
                self.archive.append(run.thread_id, [serialize_message(completed, calls)])
            return externalize_tools(messages, Path(run.folders[0]) / ".tool-results")

        config = self.config(run.thread_id)
        config["callbacks"] = [StopCallback(run.stop)]
        status, terminal = "complete", "done"
        model_index = 0
        calls = {}
        graph = None
        run.emit("start", run_id=run.id, thread_id=run.thread_id, project_id=run.project_id,
                 run=self.store.run(run.id),
                 selection={"provider": run.choice.provider, "model": run.choice.model, "thinking": run.choice.thinking})
        try:
            self.archive_messages(run.thread_id, [message])
            if run.stop.is_set():
                raise RunCancelled()
            core = self.memory.core_snapshot(project_id=run.project_id)
            tools = [*self.scoped_tools(run.folders, client_ip=run.client_ip, local_client=run.local_client),
                *self.mcp.tools(run.stop.is_set), plan.tool(), *create_memory_tools(self.memory, message.text, project_id=run.project_id,
                thread_id=run.thread_id, run_id=run.id, message_id=message.id)]
            tools.append(library_search_tool(self.library, project_id=run.project_id or 'default',
                                             projects=self.store.projects))
            project_id = run.project_id or DEFAULT_PROJECT_ID
            tools.append(delegation_tool(run.model, tools, self.model_calls,
                system_context=inject_project([], self.store.project(project_id), folders=run.folders),
                library_tool=delegated_library_tool(self.library, project_id=project_id),
                should_stop=run.stop.is_set, record_call=lambda call, values: record_call(call, values, "delegation"),
                publish=publish_delegation))
            graph = create_agent_graph(
                run.model, tools, checkpointer=self.checkpointer, should_stop=run.stop.is_set,
                prepare_messages=prepare, model_calls=self.model_calls, process_tools=process_tools,
                model_identity={"provider": run.choice.provider, "model": run.choice.model},
                record_call=record_call,
            )
            if graph.get_state(config).next:
                self.settle(graph, config, "上次执行中断，可以继续当前对话。", "interrupted")
            for mode, data in graph.stream(
                {"messages": [self.system_message, message]}, config,
                stream_mode=["messages", "updates"],
            ):
                if run.stop.is_set():
                    continue
                stream_id = f"stream-{run.id}-{model_index}"
                if mode == "messages":
                    chunk, metadata = data
                    if metadata.get("langgraph_node") == "model":
                        run.emit("delta", message_id=stream_id, text=chunk.text, thinking=thinking_text(chunk))
                    continue
                for node, update in data.items():
                    if not isinstance(update, dict):
                        continue
                    logger.info("run=%s node=%s", run.id, node)
                    for completed in update.get("messages", []):
                        if isinstance(completed, AIMessage):
                            self.archive_messages(run.thread_id, [completed])
                            run.emit("message", message=serialize_message(completed), replace_id=stream_id)
                            model_index += 1
                            for call in completed.tool_calls:
                                calls[call["id"]] = call
                                run.emit("tool_start", message={
                                    "id": f"tool-{call['id']}", "role": "tool", "name": call["name"],
                                    "args": call["args"], "content": "", "thinking": "", "images": [], "status": "running",
                                })
                                logger.info("run=%s tool=%s args=%s", run.id, call["name"], call["args"])
                        elif isinstance(completed, ToolMessage):
                            run.emit("tool_end", message=serialize_message(completed, calls), replace_id=f"tool-{completed.tool_call_id}")
                            logger.info("run=%s tool=%s status=%s", run.id, completed.name, completed.status)
            if run.stop.is_set():
                raise RunCancelled()
            messages = graph.get_state(config).values.get("messages", [])
            if not messages or not isinstance(messages[-1], AIMessage) or not messages[-1].text:
                raise ValueError("模型未返回正式回答，请重试。")
        except Exception as error:
            if isinstance(error, RunCancelled) or run.stop.is_set():
                status, terminal, reason = "cancelled", "cancelled", "任务已停止。"
            elif isinstance(error, GraphRecursionError):
                status, terminal, reason = "failed", "error", "已达到执行步数上限，本轮停止。"
            elif isinstance(error, APIStatusError):
                status, terminal = "failed", "error"
                reason = f"模型服务返回 HTTP {error.status_code}，请检查模型配置及图片、工具调用支持情况。"
            else:
                status, terminal, reason = "failed", "error", f"执行失败，{error}"
            logger.warning("run=%s %s", run.id, reason)
            try:
                if graph is not None:
                    self.settle(graph, config, reason, status)
            except Exception:
                logger.exception("无法保存中断状态 run=%s", run.id)
            run.emit("notice", message=reason, status=status)
        finally:
            try:
                plan.finish("任务已停止，步骤结果尚未确认。" if status == "cancelled" else "任务已结束，此步骤尚未确认完成。")
            except Exception:
                logger.exception("无法保存任务清单 run=%s", run.id)
            try:
                if graph is not None:
                    self.archive_messages(run.thread_id, graph.get_state(config).values.get("messages", []))
                    prune_checkpoints(self.checkpointer, run.thread_id)
            except Exception:
                logger.exception("无法归档或回收检查点 run=%s", run.id)
            self.store.finish(run.thread_id, run.id, status, max(0, round((time.monotonic() - run.started_monotonic) * 1000)))
            self.memory.finish_run(run.id, successful=status == "complete")
            run.emit(terminal, run_id=run.id, thread_id=run.thread_id, run=self.store.run(run.id))
            with self.lock:
                self.runs.pop(run.id, None)

    def close(self) -> None:
        with self.lock:
            runs = list(self.runs.values())
        for run in runs:
            run.stop.set()
        for run in runs:
            if run.worker is not None:
                run.worker.join()
        self.model_calls.close()
        self.resources.close()
