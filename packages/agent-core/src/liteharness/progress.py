"""Run-scoped task plans, validated and committed before publication."""

import threading
from collections.abc import Callable
from typing import Literal

from langchain_core.tools import tool
from pydantic import BaseModel, Field


class TaskStep(BaseModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,40}$")
    title: str = Field(min_length=1, max_length=160)
    status: Literal["pending", "running", "done", "failed"]
    note: str = Field(default="", max_length=500)


def finish_steps(steps: list[dict], reason: str) -> list[dict]:
    return [{**step, "status": "failed", "note": reason} if step["status"] in ("pending", "running") else dict(step) for step in steps]


class TaskPlan:
    def __init__(self, publish: Callable[[list[dict]], None] | None = None):
        self.steps: list[dict] = []
        self.closed = False
        self.lock = threading.RLock()
        self.publish = publish or (lambda steps: None)

    def update(self, steps: list[TaskStep]) -> list[dict]:
        values = [TaskStep.model_validate(item).model_dump() for item in steps]
        if not 1 <= len(values) <= 12 or len({item["id"] for item in values}) != len(values):
            raise ValueError("清单需有 1–12 个步骤，且 ID 不可重复。")
        if any(not item["title"].strip() for item in values) or sum(item["status"] == "running" for item in values) > 1:
            raise ValueError("标题不能为空，最多一个步骤正在进行。")
        with self.lock:
            if self.closed:
                raise ValueError("任务已结束，不能再修改清单。")
            self.publish(values)
            self.steps = values
            return [dict(item) for item in values]

    def finish(self, reason="任务已结束，此步骤尚未确认完成。"):
        with self.lock:
            if self.closed:
                return
            values = finish_steps(self.steps, reason)
            if values != self.steps:
                self.publish(values)
                self.steps = values
            self.closed = True

    def tool(self):
        @tool
        def update_task_plan(steps: list[TaskStep]) -> list[dict]:
            """创建或完整更新本轮任务清单，状态 pending/running/done/failed。复杂任务使用，最多一个 running；完成须有实际验证。"""
            return self.update(steps)
        return update_task_plan
