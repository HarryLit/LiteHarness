"""Memory-only API routes, separate from project/workspace management."""

from contextlib import contextmanager
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Query
from pydantic import BaseModel, Field

from liteharness.memory_backend import MemoryUnavailable
from liteharness.projects import DEFAULT_PROJECT_ID


class MemoryValue(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    category: Literal["preference", "fact", "convention", "decision", "path"] = "preference"


class ManualMemory(MemoryValue):
    group: str = Field(pattern=r"^[0-9a-f]{32}$")
    key: str = Field(min_length=1, max_length=100)
    project_ids: list[str] = Field(default_factory=list, max_length=100)
    memory_id: str | None = Field(default=None, min_length=1, max_length=100)
    source_project_id: str | None = None


class MemoryEnabled(BaseModel):
    enabled: bool


class PinMemory(BaseModel):
    pinned: bool


class ChatMemorySearch(BaseModel):
    query: str = ""
    project_id: str | None = None
    run_id: str = Field(pattern=r"^cli_[0-9a-f]{32}$")


class CollectionRequest(BaseModel):
    text: str = Field(min_length=1, max_length=100000)
    project_id: str | None = None


class FinishRequest(BaseModel):
    run_id: str = Field(pattern=r"^cli_[0-9a-f]{32}$")
    successful: bool = True


class ChatMemoryRequest(BaseModel):
    action: Literal["save", "delete", "queue"]
    request_text: str = Field(max_length=100000)
    evidence: str = Field(min_length=1, max_length=2000)
    scope: Literal["global", "project"]
    project_id: str | None = None
    key: str = Field(default="", max_length=100)
    content: str = Field(default="", max_length=2000)
    category: Literal["preference", "fact", "convention", "decision", "path"] = "fact"
    conflict_id: str | None = None
    run_id: str = Field(pattern=r"^cli_[0-9a-f]{32}$")


class OriginalLookup(BaseModel):
    original_text: str | None = Field(default=None, min_length=1, max_length=2000)
    message_id: str | None = Field(default=None, min_length=1, max_length=128)
    project_id: str | None = None


@contextmanager
def errors():
    try:
        yield
    except HTTPException:
        raise
    except MemoryUnavailable as error:
        raise HTTPException(503, str(error)) from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    except Exception:
        raise HTTPException(503, "记忆服务暂时不可用，请检查记忆模型配置与后台状态。") from None


router = APIRouter()


def service(request, project_id=None):
    runtime = request.app.state.runtime
    if project_id == DEFAULT_PROJECT_ID:
        raise HTTPException(404, "默认项目没有独立记忆范围，请使用全局记忆。")
    if project_id is not None and runtime.store.project(project_id) is None:
        raise HTTPException(404, "项目不存在。")
    return runtime.memory


@router.get("/api/memory/settings")
def settings(request: Request):
    return {"enabled": service(request).enabled()}


@router.get("/api/memory/core")
def core(request: Request, project_id: str | None = None):
    return {"content": service(request, project_id).core_snapshot(project_id=project_id)}


@router.post("/api/memory/chat-search")
def chat_search(body: ChatMemorySearch, request: Request):
    with errors():
        return service(request, body.project_id).search_for_chat(**body.model_dump())


@router.put("/api/memory/facts/{memory_id}/pin")
def pin(memory_id: str, body: PinMemory, request: Request, project_id: str | None = None):
    with errors():
        service(request, project_id).set_pinned(memory_id, body.pinned, project_id=project_id)
        return {"pinned": body.pinned}


@router.put("/api/memory/settings")
def enabled(body: MemoryEnabled, request: Request):
    service(request).set_enabled(body.enabled)
    return {"enabled": service(request).enabled()}


@router.get("/api/memory/status")
def status(request: Request):
    return service(request).status()


@router.get("/api/memory/reindex")
def memory_index_status(request: Request):
    return service(request).index_status()


@router.post("/api/memory/reindex", status_code=202)
def reindex_memory(request: Request):
    with errors():
        return service(request).start_index_update()


@router.post("/api/memory/jobs/{job_id}/reconcile")
def reconcile(job_id: str, request: Request):
    with errors():
        return service(request).reconcile(job_id)


@router.post("/api/memory/jobs/{job_id}/retry-delete")
def retry_delete(job_id: str, request: Request):
    with errors():
        return service(request).retry_delete(job_id)


@router.get("/api/memories")
def memories(request: Request, query: str = "", project_id: str | None = None, include_original: bool = False):
    with errors():
        return service(request, project_id).search(query, project_id=project_id, include_original=include_original)


@router.post("/api/memory/manual")
def save_manual(body: ManualMemory, request: Request):
    with errors():
        for project_id in set(body.project_ids):
            service(request, project_id)
        return service(request, body.source_project_id).save_manual_group(**body.model_dump())


@router.get("/api/memory/facts/{memory_id}")
def memory_fact(memory_id: str, request: Request, project_id: str | None = None):
    with errors():
        row = service(request, project_id).memory_with_original(memory_id, project_id=project_id)
        if row is None:
            raise HTTPException(404, "指定范围内没有该记忆。")
        return row


@router.post("/api/memory/originals/lookup")
def lookup_original(body: OriginalLookup, request: Request):
    with errors():
        return service(request, body.project_id).find_by_original(**body.model_dump())


@router.get("/api/memory/recall")
def recall(request: Request, query: str = "", project_id: str | None = None, max_chars: int = Query(default=4000, ge=0, le=4000)):
    return service(request, project_id).recall(query, project_id=project_id, max_chars=max_chars)


@router.post("/api/memory/requests")
def collect(body: CollectionRequest, request: Request):
    import uuid
    identifier = "cli_" + uuid.uuid4().hex
    project_id = None if body.project_id == DEFAULT_PROJECT_ID else body.project_id
    result = service(request, project_id).process_request(body.text, project_id=project_id,
        run_id=identifier, message_id=identifier)
    return {**result, "run_id": identifier}


@router.post("/api/memory/finish")
def finish(body: FinishRequest, request: Request):
    service(request).finish_run(body.run_id, successful=body.successful)
    return {"ok": True}


@router.post("/api/memory/chat-operation")
def chat_operation(body: ChatMemoryRequest, request: Request):
    with errors():
        return service(request, body.project_id).apply_chat_memory(**body.model_dump(), message_id=body.run_id)


@router.put("/api/memories/{key:path}")
def save(key: str, body: MemoryValue, request: Request, project_id: str | None = None):
    with errors():
        return service(request, project_id).save(key, body.content, project_id=project_id, category=body.category)


@router.delete("/api/memories/{key:path}")
def delete(key: str, request: Request, project_id: str | None = None):
    with errors():
        return {"deleted": service(request, project_id).delete(key, project_id=project_id)}
