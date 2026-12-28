import asyncio
import io
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile, Query
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field
from openai import APIError

from apps.api.capability_settings import router as capability_settings_router
from apps.api.client_environment import is_desktop_request, is_local_request, require_local
from apps.api.host_file_picker import host_file_picker_router
from apps.api.library_api import library_error, router as library_router
from apps.api.memory_api import router as memory_router
from apps.api.project_files import router as project_files_router
from apps.api.remote_operator import can_approve_remotely, install_remote_operator_auth, is_remote_operator
from apps.api.runtime import AgentRuntime
from apps.api.run_events import TERMINAL_EVENTS
from apps.api.storage import now
from apps.api.folder_picker import router as folder_picker_router, validate_folders
from apps.api.model_selection import ModelChoice
from liteharness.config import ConfigError
from liteharness.commands import CommandCatalog
from liteharness.knowledge.library import LibraryError
from liteharness.model_calls import ModelBusyError
from liteharness.context_limits import context_steps, output_steps, normalize_reserve


class ThreadRename(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=80)
    project_id: str | None = Field(default=None, min_length=1, max_length=100)


class ThreadLibrary(BaseModel):
    use_library: bool = False


class ThreadPin(BaseModel):
    pinned: bool


class ThreadCreate(ThreadLibrary):
    project_id: str | None = Field(default=None, min_length=1, max_length=100)


class ProjectValue(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    folders: list[str] | None = Field(default=None, max_length=20)


class ContextChoice(BaseModel):
    provider: str
    model: str
    thinking: str = "auto"


class ContextSettings(ContextChoice):
    context_window: int | None = Field(default=None, ge=8192, le=100000000)
    output_reserve: int | None = Field(default=None, ge=4096, le=1000000)


class SummaryApply(BaseModel):
    token: str


class SlashCommandInput(BaseModel):
    text: str = Field(max_length=100000)


class WriteDecision(BaseModel):
    decision: Literal["once", "conversation", "deny"]


class RunPermission(BaseModel):
    permission_mode: Literal["workspace", "full_access"]


def create_app(root: Path | None = None, *, model: BaseChatModel | None = None, web_dir: Path | None = None) -> FastAPI:
    root = root or Path(__file__).resolve().parents[2]

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        runtime = await asyncio.to_thread(AgentRuntime, root, model)
        app.state.runtime = runtime
        handler = logging.FileHandler(runtime.api_log.directory / "agent.log", encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        loggers = [logging.getLogger("apps.api"), logging.getLogger("liteharness")]
        for logger in loggers:
            logger.setLevel(logging.INFO)
            logger.addHandler(handler)
        try:
            yield
        finally:
            await asyncio.to_thread(runtime.close)
            for logger in loggers:
                logger.removeHandler(handler)
            handler.close()

    app = FastAPI(title="LiteHarness API", lifespan=lifespan)
    install_remote_operator_auth(app, root)
    app.include_router(capability_settings_router(root))
    app.include_router(memory_router)
    app.include_router(project_files_router)
    app.include_router(folder_picker_router)
    app.include_router(host_file_picker_router(root))
    app.add_exception_handler(LibraryError, library_error)
    app.include_router(library_router)

    def run_approvals(run_id, request):
        local, operator = is_local_request(request), can_approve_remotely(request)
        if not (local or operator):
            raise HTTPException(403, "远程操作审批需要先以操作员身份登录。")
        runtime = request.app.state.runtime
        with runtime.lock:
            run = runtime.runs.get(run_id)
            if run is None or run.parent is not None or not run.approval_enabled or run.stopped():
                raise HTTPException(404, "审批任务已结束。")
            if run.local_client:
                require_local(request)
            return run.approvals

    @app.get("/api/runs/{run_id}/write-approvals")
    def write_approvals(run_id: str, request: Request):
        return run_approvals(run_id, request).list_pending()

    @app.post("/api/runs/{run_id}/write-approvals/{approval_id}")
    def decide_write(run_id: str, approval_id: str, body: WriteDecision, request: Request):
        if not run_approvals(run_id, request).decide(approval_id, body.decision):
            raise HTTPException(409, "此审批已处理或选项无效。")
        return {"ok": True}

    @app.patch("/api/runs/{run_id}/permission")
    def change_run_permission(run_id: str, body: RunPermission, request: Request):
        if not (is_local_request(request) or is_remote_operator(request)):
            raise HTTPException(403, "修改任务权限需要本机访问或远程操作员登录。")
        runtime = request.app.state.runtime
        with runtime.lock:
            run = runtime.runs.get(run_id)
            if run is None or run.parent is not None or run.stopped():
                raise HTTPException(404, "当前任务已结束。")
            if run.local_client:
                require_local(request)
            if not run.approval_enabled:
                raise HTTPException(403, "当前任务不支持修改权限。")
            run.full_access = body.permission_mode == "full_access"
            run.emit("permission", permission_mode=body.permission_mode)
        return body

    @app.get("/api/commands")
    def list_commands():
        return CommandCatalog(root / "commands").list("web")

    @app.post("/api/commands/resolve")
    def resolve_command(payload: SlashCommandInput):
        try:
            return CommandCatalog(root / "commands").resolve(payload.text, "web")
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @app.get("/api/health")
    def health(request: Request):
        return {"status": "ok", "model": getattr(request.app.state.runtime.model, "model_name", "configured"),
                "full_access_allowed": is_local_request(request) or is_remote_operator(request),
                "write_approvals_allowed": is_local_request(request) or can_approve_remotely(request)}

    @app.get("/api/threads")
    def threads(request: Request, project_id: str | None = None, unassigned: bool = False):
        require_project(request.app.state.runtime, project_id)
        if unassigned and project_id:
            raise HTTPException(422, "不能同时指定项目与旧版默认项目筛选参数。")
        return request.app.state.runtime.store.list(project_id=project_id, filter_project=unassigned or project_id is not None)

    def require_project(runtime, project_id):
        if project_id is not None and runtime.store.project(project_id) is None:
            raise HTTPException(404, "项目不存在。")

    @app.get("/api/workspace")
    def default_workspace(request: Request):
        return {"folders": request.app.state.runtime.project_folders(None)}

    @app.get("/api/projects")
    def projects(request: Request):
        runtime = request.app.state.runtime
        return [{**project, "effective_folders": runtime.project_folders(project["id"])} for project in runtime.store.projects()]

    @app.post("/api/projects", status_code=201)
    def create_project(body: ProjectValue, request: Request):
        name = body.name.strip()
        if not name:
            raise HTTPException(422, "项目名称不能为空。")
        runtime = request.app.state.runtime
        try:
            folders = validate_folders(body.folders or [])
        except ValueError as error:
            raise HTTPException(422, str(error))
        project = runtime.store.create_project(name, folders)
        return {**project, "effective_folders": runtime.project_folders(project["id"])}

    @app.patch("/api/projects/{project_id}")
    def rename_project(project_id: str, body: ProjectValue, request: Request):
        runtime = request.app.state.runtime
        require_project(runtime, project_id)
        name = body.name.strip()
        if not name:
            raise HTTPException(422, "项目名称不能为空。")
        try:
            folders = validate_folders(body.folders) if body.folders is not None else None
        except ValueError as error:
            raise HTTPException(422, str(error))
        try:
            project = runtime.store.rename_project(project_id, name, folders)
        except ValueError as error:
            raise HTTPException(422, str(error))
        return {**project, "effective_folders": runtime.project_folders(project_id)}

    @app.get("/api/models")
    def models(request: Request):
        return request.app.state.runtime.registry.catalog()

    @app.get("/api/capabilities")
    def capabilities(request: Request):
        runtime = request.app.state.runtime
        return {"skills": runtime.skills.catalog(), "skill_errors": runtime.skills.errors, "mcp": runtime.mcp.catalog()}

    @app.post("/api/threads", status_code=201)
    def create_thread(request: Request, body: ThreadCreate | None = None):
        runtime = request.app.state.runtime
        project_id = body.project_id if body else None
        require_project(runtime, project_id)
        thread = runtime.store.create(project_id, use_library=body.use_library if body else False)
        runtime.usage_ledger.ensure_session(thread["id"])
        return thread

    @app.put("/api/threads/{thread_id}/library")
    def set_thread_library(thread_id: str, body: ThreadLibrary, request: Request):
        runtime = request.app.state.runtime
        with runtime.lock:
            thread = runtime.store.set_library_usage(thread_id, body.use_library)
        if thread is None:
            raise HTTPException(404, "会话不存在。")
        return thread

    @app.put("/api/threads/{thread_id}/pin")
    def set_thread_pin(thread_id: str, body: ThreadPin, request: Request):
        runtime = request.app.state.runtime
        with runtime.lock:
            thread = runtime.store.set_pinned(thread_id, body.pinned)
        if thread is None:
            raise HTTPException(404, "会话不存在。")
        return thread

    @app.patch("/api/threads/{thread_id}")
    def rename_thread(thread_id: str, body: ThreadRename, request: Request):
        runtime = request.app.state.runtime
        with runtime.lock:
            thread = runtime.store.get(thread_id)
            if thread is None:
                raise HTTPException(404, "会话不存在。")
            if not body.model_fields_set or ("title" in body.model_fields_set and not (body.title or "").strip()):
                raise HTTPException(422, "会话名称不能为空，且至少需要一个更新字段。")
            if "project_id" in body.model_fields_set:
                require_project(runtime, body.project_id)
                if thread["project_locked"] or thread["active_run_id"] or thread_id in runtime.maintenance:
                    raise HTTPException(409, "会话已产生交互，不能更换项目。")
                thread = runtime.store.move(thread_id, body.project_id)
                runtime.previews.pop(thread_id, None)
            if body.title is not None:
                thread = runtime.store.rename(thread_id, body.title.strip())
            return thread

    @app.delete("/api/threads/{thread_id}")
    def delete_thread(thread_id: str, request: Request):
        result = request.app.state.runtime.delete_thread(thread_id)
        if result == "missing":
            raise HTTPException(404, "会话不存在。")
        if result == "busy":
            raise HTTPException(409, "会话正在执行，请结束后再删除。")
        return {"deleted": True}

    @app.get("/api/search/threads")
    def search_threads(request: Request, q: str = Query("", max_length=200), limit: int = Query(50, ge=1, le=100)):
        runtime = request.app.state.runtime
        query = q.strip()
        matches = runtime.archive.search_threads(query) if query else {}
        return {"items": [{"thread": thread, "preview": matches.get(thread["id"], "")}
                          for thread in runtime.store.list()
                          if not query or query.casefold() in thread["title"].casefold() or thread["id"] in matches][:limit]}

    @app.get("/api/threads/{thread_id}/messages")
    def messages(thread_id: str, request: Request, before: int | None = Query(None, ge=1), limit: int = Query(50, ge=1, le=200)):
        runtime = request.app.state.runtime
        thread = runtime.store.get(thread_id)
        if thread is None:
            raise HTTPException(404, "会话不存在。")
        return {"thread": thread, **runtime.history_page(thread_id, before, limit)}

    @app.get("/api/threads/{thread_id}/message-index")
    def message_index(thread_id: str, request: Request):
        runtime = request.app.state.runtime
        require_thread(runtime, thread_id)
        items = runtime.archive.user_index(thread_id)
        runs = runtime.store.runs_for_thread(thread_id)
        for item in items:
            item["created_at"] = runs.get(item["id"], {}).get("started_at")
        return {"items": items}

    @app.get("/api/threads/{thread_id}/message-window")
    def message_window(thread_id: str, request: Request, around: str | None = None,
                       after: int | None = Query(None, ge=1), limit: int = Query(50, ge=1, le=200)):
        runtime = request.app.state.runtime
        require_thread(runtime, thread_id)
        if (around is None) == (after is None):
            raise HTTPException(422, "请指定定位消息或后续游标。")
        page = runtime.archive.window(thread_id, around=around, after=after, limit=limit)
        if page is None:
            raise HTTPException(404, "消息不存在。")
        page["messages"] = runtime.add_runs(thread_id, page["messages"])
        return page

    def require_thread(runtime, thread_id):
        if runtime.store.get(thread_id) is None:
            raise HTTPException(404, "会话不存在。")

    @app.get("/api/threads/{thread_id}/usage")
    def session_usage(thread_id: str, request: Request):
        runtime = request.app.state.runtime
        require_thread(runtime, thread_id)
        return runtime.usage_ledger.summary(thread_id)

    @app.get("/api/threads/{thread_id}/model-requests")
    def model_requests(thread_id: str, request: Request, offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100)):
        runtime = request.app.state.runtime
        require_thread(runtime, thread_id)
        ledger = runtime.usage_ledger
        with ledger.lock:
            rows = ledger.connection.execute("SELECT id,call_id,run_id,child_thread_id,root_run_id,purpose,provider,model,started_at,finished_at,status,input_tokens,output_tokens,cached_tokens,cache_status,capture_source FROM model_requests WHERE thread_id=? OR child_thread_id=? ORDER BY started_at DESC,id DESC LIMIT ? OFFSET ?", (thread_id, thread_id, limit + 1, offset)).fetchall()
        return {"items": [dict(row) for row in rows[:limit]], "next_offset": offset + limit if len(rows) > limit else None}

    @app.get("/api/threads/{thread_id}/model-requests/{request_id}")
    def model_request(thread_id: str, request_id: str, request: Request):
        import base64
        runtime = request.app.state.runtime
        require_thread(runtime, thread_id)
        ledger = runtime.usage_ledger
        with ledger.lock:
            row = ledger.connection.execute("SELECT * FROM model_requests WHERE id=? AND (thread_id=? OR child_thread_id=?)", (request_id, thread_id, thread_id)).fetchone()
        if row is None:
            raise HTTPException(404, "请求记录不存在。")
        result = dict(row)
        # Exact bytes, including compressed responses; no lossy UTF-8 conversion.
        for field in ("request_body", "response_body", "decoded_response_body"):
            value = result.pop(field)
            result[field + "_base64"] = base64.b64encode(value).decode() if value is not None else None
        return result

    @app.get("/api/threads/{thread_id}/context")
    def context(thread_id: str, request: Request, provider: str | None = None, model: str | None = None):
        runtime = request.app.state.runtime
        require_thread(runtime, thread_id)
        default = runtime.registry.default
        try:
            return runtime.context_usage(thread_id, ModelChoice(provider or default.provider, model or default.model))
        except (ConfigError, ValueError) as error:
            raise HTTPException(422, str(error))

    @app.get("/api/context")
    def new_context(request: Request, provider: str | None = None, model: str | None = None, project_id: str | None = None):
        runtime = request.app.state.runtime
        require_project(runtime, project_id)
        default = runtime.registry.default
        try:
            return runtime.context_usage(None, ModelChoice(provider if provider is not None else default.provider, model or default.model), project_id=project_id)
        except (ConfigError, ValueError) as error:
            raise HTTPException(422, str(error))

    @app.put("/api/context/settings")
    def context_settings(body: ContextSettings, request: Request):
        runtime = request.app.state.runtime
        try:
            definition = runtime.registry.model_definition(ModelChoice(body.provider, body.model, body.thinking))
            maximum = definition.get("context_window")
            window = body.context_window if body.context_window is not None else maximum
            if maximum and window not in context_steps(maximum):
                raise ValueError("上下文窗口必须选择模型滑块中的档位，且不能超过模型上限。")
            if not maximum and window is not None and window % 4096:
                raise ValueError("上下文窗口必须使用 4k 的整数倍。")
            output_maximum = definition.get("max_output_tokens")
            reserve = body.output_reserve if body.output_reserve is not None else output_maximum or 4096
            if (output_maximum and reserve not in output_steps(output_maximum)) or (not output_maximum and reserve % 4096):
                raise ValueError("输出预留必须选择滑块中的档位，且不能超过模型上限。")
            reserve = normalize_reserve(reserve, output_maximum, window)
            runtime.archive.save_settings(body.provider, body.model, window, reserve)
        except ValueError as error:
            raise HTTPException(422, str(error))
        return {"status": "saved"}

    def summarize_thread(thread_id: str, body: ContextChoice, request: Request, *, compact: bool):
        runtime = request.app.state.runtime
        require_thread(runtime, thread_id)
        try:
            action = runtime.compact_summary if compact else runtime.preview_summary
            return action(thread_id, ModelChoice(body.provider, body.model, body.thinking))
        except (ValueError, ConfigError) as error:
            raise HTTPException(409, str(error))
        except ModelBusyError as error:
            raise HTTPException(429, str(error))
        except APIError:
            raise HTTPException(502, "摘要模型调用失败，请检查服务商连接与配置后重试；原上下文未修改。") from None

    @app.post("/api/threads/{thread_id}/summary/preview")
    def preview_summary(thread_id: str, body: ContextChoice, request: Request):
        return summarize_thread(thread_id, body, request, compact=False)

    @app.post("/api/threads/{thread_id}/summary/compact")
    def compact_summary(thread_id: str, body: ContextChoice, request: Request):
        return summarize_thread(thread_id, body, request, compact=True)

    @app.post("/api/threads/{thread_id}/summary/apply")
    def apply_summary(thread_id: str, body: SummaryApply, request: Request):
        runtime = request.app.state.runtime
        require_thread(runtime, thread_id)
        try:
            return runtime.apply_summary(thread_id, body.token)
        except ValueError as error:
            raise HTTPException(409, str(error))

    @app.get("/api/threads/{thread_id}/export")
    def export_history(thread_id: str, request: Request):
        runtime = request.app.state.runtime
        require_thread(runtime, thread_id)
        return {"thread": runtime.store.get(thread_id), "messages": runtime.history(thread_id)}

    @app.post("/api/runs/{run_id}/cancel")
    def cancel(run_id: str, request: Request):
        stopped = request.app.state.runtime.cancel(run_id)
        return {"status": "stopping" if stopped else "finished"}

    @app.get("/api/attachments/{identifier}")
    def attachment(identifier: str, request: Request):
        try:
            path = request.app.state.runtime.attachments.path(identifier)
        except ValueError:
            raise HTTPException(404, "附件不存在。")
        if not path.is_file():
            raise HTTPException(404, "附件不存在。")
        return FileResponse(path)

    def stream_run(request: Request, run, *, after=None):
        async def events():
            cursor = after
            last_sent = time.monotonic()
            while not await request.is_disconnected():
                cursor, batch = await asyncio.to_thread(run.events.read, cursor)
                if not batch and time.monotonic() - last_sent >= 10:
                    yield "\n"
                    last_sent = time.monotonic()
                for event in batch:
                    yield json.dumps(event, ensure_ascii=False) + "\n"
                    last_sent = time.monotonic()
                    if event["type"] in TERMINAL_EVENTS:
                        return

        return StreamingResponse(events(), media_type="application/x-ndjson", headers={"Cache-Control": "no-cache"})

    @app.get("/api/threads/{thread_id}/runs/{run_id}/events")
    def follow_run(thread_id: str, run_id: str, request: Request):
        runtime = request.app.state.runtime
        with runtime.lock:
            run = runtime.runs.get(run_id)
            if run is None or run.parent is not None or run.thread_id != thread_id:
                raise HTTPException(404, "任务已结束或不存在。")
        if run.local_client:
            require_local(request)
        elif run.remote_operator and not (is_local_request(request) or can_approve_remotely(request)):
            raise HTTPException(403, "重连操作员任务需要以操作员身份登录。")
        return stream_run(request, run)

    @app.post("/api/chat")
    async def chat(
        request: Request,
        thread_id: str = Form(...),
        message: str = Form(""),
        revise_message_id: str | None = Form(None),
        image: UploadFile | None = File(None),
        images: list[UploadFile] | None = File(None),
        model_provider: str | None = Form(None),
        model_name: str | None = Form(None),
        model_thinking: str | None = Form(None),
        permission_mode: Literal["workspace", "full_access"] = Form("workspace"),
    ):
        received_at = now()
        received_monotonic = time.monotonic()
        runtime = request.app.state.runtime
        local_client = is_local_request(request)
        remote_operator = is_remote_operator(request)
        if permission_mode == "full_access" and not (local_client or remote_operator):
            raise HTTPException(403, "完全权限需要本机访问或远程操作员登录。")
        if runtime.store.get(thread_id) is None:
            raise HTTPException(404, "会话不存在。")
        uploaded_images = ([image] if image is not None else []) + (images or [])
        if revise_message_id is not None and uploaded_images:
            raise HTTPException(422, "修改提问时会保留原有图片。")
        if len(uploaded_images) > 10:
            raise HTTPException(422, "每条消息最多添加 10 张图片。")
        content = []
        if message.strip():
            content.append({"type": "text", "text": message.strip()})
        validated = []
        for uploaded_image in uploaded_images:
            data = await uploaded_image.read(10 * 1024 * 1024 + 1)
            await uploaded_image.close()
            if len(data) > 10 * 1024 * 1024:
                raise HTTPException(413, "已达图片大小上限，请选择不超过 10 MB 的图片。")
            try:
                with Image.open(io.BytesIO(data)) as uploaded:
                    image_format = uploaded.format.lower()
                    uploaded.verify()
                if image_format not in {"png", "jpeg", "webp", "gif"}:
                    raise ValueError()
            except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                raise HTTPException(422, "请上传有效的 PNG、JPEG、WebP 或 GIF 图片。")
            validated.append((data, image_format))
        if not content and not validated and revise_message_id is None:
            raise HTTPException(422, "请输入文字或选择图片。")
        default = runtime.registry.default
        choice = ModelChoice(
            default.provider if model_provider is None else model_provider,
            default.model if model_name is None else model_name,
            default.thinking if model_thinking is None else model_thinking,
        )
        run_options = dict(choice=choice, started_at=received_at, started_monotonic=received_monotonic,
                           client_ip=request.client.host if request.client else None, local_client=local_client,
                           remote_operator=can_approve_remotely(request), full_access=permission_mode == "full_access")
        try:
            if revise_message_id is not None:
                run = await asyncio.to_thread(runtime.start_revision, thread_id, revise_message_id, message.strip(), **run_options)
                if run is None:
                    raise HTTPException(409, "该会话有任务正在执行，请先等待或停止任务。")
                return {"thread_id": run.thread_id}
            definition = runtime.registry.model_definition(choice)
            if definition.get("vision") is False:
                previous = runtime.history(thread_id)
                if validated or any(item["images"] for item in previous):
                    raise ConfigError("该模型不支持图片，请选择支持图片的模型，或新建文字对话。")
            for data, image_format in validated:
                url = await asyncio.to_thread(runtime.attachments.save, data, image_format)
                content.append({"type": "image_url", "image_url": {"url": url}})
            run = runtime.start(thread_id, HumanMessage(content=content), **run_options)
        except LookupError as error:
            raise HTTPException(404, str(error))
        except (ConfigError, ValueError) as error:
            raise HTTPException(422, str(error))
        if run is None:
            raise HTTPException(409, "该会话有任务正在执行，请先等待或停止任务。")

        return stream_run(request, run, after=0)

    web = web_dir if web_dir is not None else root / "apps" / "web" / "dist"
    if (web / "index.html").is_file() and (web / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=web / "assets"), name="assets")

        @app.get("/")
        def index():
            return FileResponse(web / "index.html")

    return app


def create_deployment_app() -> FastAPI:
    state = os.environ.get("LITEHARNESS_STATE_DIR")
    web = os.environ.get("LITEHARNESS_WEB_DIR")
    return create_app(Path(state).resolve() if state else None, web_dir=Path(web).resolve() if web else None)


app = create_deployment_app()
