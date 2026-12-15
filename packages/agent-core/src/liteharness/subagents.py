"""Session creation and result collection shared by Web and CLI."""

import json
import re
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Annotated, Literal

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import InjectedToolCallId, tool
from pydantic import Field, StringConstraints

MAX_AGENT_LAYERS = 3
CHILD_TIMEOUT_SECONDS = 60
TaskText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
AgentMode = Literal["spawn", "fork"]


def completed_history(messages):
    """Seed a fork with the active summary and successful, balanced turns."""
    retained = []
    turn = []

    def retain_turn():
        if not turn:
            return
        last = turn[-1]
        if not (isinstance(last, AIMessage) and last.text.strip() and not last.tool_calls
                and not last.response_metadata.get("run_status")):
            return
        calls = [call["id"] for message in turn if isinstance(message, AIMessage) for call in message.tool_calls]
        results = [message.tool_call_id for message in turn if isinstance(message, ToolMessage)]
        if sorted(calls) == sorted(results):
            retained.extend(turn)

    for message in messages:
        if not turn and isinstance(message, SystemMessage):
            retained.append(message)
        elif isinstance(message, HumanMessage):
            retain_turn()
            turn = [message]
        elif turn:
            turn.append(message)
    retain_turn()
    return deepcopy(retained)


def result_sources(messages, answer):
    cited = set(re.findall(r"#source-([a-zA-Z0-9_-]+)\)", answer))
    sources = {}
    for message in messages:
        if isinstance(message, ToolMessage) and message.name == "search_library" and message.status != "error":
            try:
                rows = json.loads(message.content)
            except (ValueError, TypeError):
                continue
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, dict) and row.get("id") in cited and len(sources) < 3:
                        sources[row["id"]] = row
    return list(sources.values())


@dataclass
class DelegationBudget:
    remaining: int = 4
    lock: threading.Lock = field(default_factory=threading.Lock)

    def reserve(self, layer, count):
        with self.lock:
            if layer >= MAX_AGENT_LAYERS:
                raise ValueError("最多三层 Agent（含主 Agent）。")
            if count > self.remaining:
                raise ValueError(f"本轮委派额度还剩 {self.remaining} 项。")
            self.remaining -= count


def delegation_tools(execute=None, *, layer=1, budget=None, parallelism=2,
                     should_stop=lambda: False, publish=lambda _call_id, _items: None):
    budget = budget if budget is not None else DelegationBudget()

    def dispatch(mode, tasks, call_id):
        if execute is None:
            raise RuntimeError("当前未关联会话运行。")
        if should_stop():
            raise ValueError("当前任务已停止。")
        budget.reserve(layer, len(tasks))
        items = [{"task_id": uuid.uuid4().hex, "task": task, "mode": mode,
                  "layer": layer + 1, "status": "pending"} for task in tasks]
        lock = threading.Lock()

        def publish_items(item=None, **changes):
            with lock:
                if item is not None:
                    item.update(changes)
                publish(call_id, [dict(value) for value in items])

        def run(item):
            if should_stop():
                publish_items(item, status="cancelled")
                return
            publish_items(item, status="running")
            try:
                result = execute(mode, HumanMessage(content=item["task"]), layer + 1)
            except Exception as error:
                publish_items(item, status="failed", error=str(error))
            else:
                publish_items(item, **result)

        publish_items()
        if len(items) == 1 or parallelism == 1:
            for item in items:
                run(item)
        else:
            with ThreadPoolExecutor(max_workers=len(items), thread_name_prefix="subagent") as pool:
                list(pool.map(run, items))
        return json.dumps({"tasks": items}, ensure_ascii=False)

    @tool
    def spawn_agent(task: TaskText, tool_call_id: Annotated[str, InjectedToolCallId]) -> str:
        """在当前项目启动一个普通子 Agent。它从新对话开始，请在 task 中给足任务背景与交付要求。"""
        return dispatch("spawn", [task], tool_call_id)

    @tool
    def fork_agent(task: TaskText, tool_call_id: Annotated[str, InjectedToolCallId]) -> str:
        """从当前对话已完成的轮次分支出子 Agent。补充本次任务的目标与交付要求。"""
        return dispatch("fork", [task], tool_call_id)

    @tool
    def delegate_task(tasks: Annotated[list[TaskText], Field(min_length=1, max_length=2)],
                      tool_call_id: Annotated[str, InjectedToolCallId]) -> str:
        """同时派发 1～2 项独立任务，每项在当前项目中启动一个新对话。请给足任务背景。"""
        return dispatch("spawn", tasks, tool_call_id)

    return [spawn_agent, fork_agent, delegate_task]
