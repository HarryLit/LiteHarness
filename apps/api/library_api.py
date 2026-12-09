import json

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from liteharness.knowledge.library import DocumentLibrary, LibraryError, MAX_BATCH_FILES, MAX_FILE_BYTES, MAX_NOTE_LENGTH, SearchScope

router = APIRouter(prefix="/api/library")


def library_error(_request: Request, error: LibraryError):
    return JSONResponse({"detail": str(error)}, status_code=error.status)


def library(request: Request) -> DocumentLibrary:
    return request.app.state.runtime.library


def require_project(request: Request, project_id: str | None):
    if project_id is not None and request.app.state.runtime.store.project(project_id) is None:
        raise LibraryError('项目不存在。', 404)


class DocumentProject(BaseModel):
    project_id: str | None = None


class DocumentNote(BaseModel):
    note: str = Field(max_length=MAX_NOTE_LENGTH)


@router.get("/retrieval")
def retrieval_options(request: Request):
    return {"vector": library(request).index.embedding is not None,
            "default_mode": library(request).default_search_mode, "limit": None,
            "error": request.app.state.runtime.library_configuration_error}


@router.get("/search")
def search_library(request: Request, q: str = Query(..., max_length=500),
                   project_id: str | None = None, include_global: bool = True, global_only: bool = False,
                   scope: SearchScope | None = None, current_project_id: str = 'default'):
    require_project(request, project_id)
    scope = scope or ('project' if project_id is not None else 'all')
    if global_only:
        scope = 'global'
    if scope == 'project':
        require_project(request, project_id or current_project_id)
    return library(request).search_for_agent(q, scope=scope, current_project_id=current_project_id,
                                            project_id=project_id, include_global=include_global, limit=None)


@router.post("/reindex")
def reindex_library(request: Request, only_stale: bool = False):
    return {"queued": library(request).reindex(only_stale=only_stale)}


@router.post("/retry-failed")
def retry_failed_documents(request: Request):
    return {"queued": library(request).retry_failed()}


@router.get("/sources/{document_id}")
def source_status(request: Request, document_id: str):
    return {"status": library(request).source_status(document_id)}


@router.get("/documents")
def documents(request: Request):
    return library(request).documents()


@router.post("/documents")
def upload_documents(request: Request, files: list[UploadFile] = File(...), project_id: str | None = Form(None),
                     notes: str | None = Form(None, max_length=250000)):
    require_project(request, project_id)
    if not 1 <= len(files) <= MAX_BATCH_FILES:
        raise LibraryError(f"每次最多添加 {MAX_BATCH_FILES} 个文件。")
    try:
        file_notes = json.loads(notes) if notes is not None else [''] * len(files)
    except (TypeError, ValueError):
        raise LibraryError('备注格式有误。')
    if not isinstance(file_notes, list) or len(file_notes) != len(files):
        raise LibraryError('备注需要与文件一一对应。')
    file_notes = [DocumentLibrary.validate_note(note) for note in file_notes]
    store = library(request)
    results = []
    for file, note in zip(files, file_notes, strict=True):
        name = file.filename or ""
        try:
            item = store.upload(name, file.file.read(MAX_FILE_BYTES + 1), project_id=project_id, note=note)
        except LibraryError as error:
            if error.status == 404:
                raise
            results.append({"name": name, "error": str(error)})
        else:
            results.append(item)
    return results


@router.patch('/documents/{document_id}/note')
def change_document_note(request: Request, document_id: str, body: DocumentNote):
    return library(request).set_note(document_id, body.note)


@router.patch('/documents/{document_id}/project')
def change_document_project(request: Request, document_id: str, body: DocumentProject):
    require_project(request, body.project_id)
    return library(request).set_project(document_id, body.project_id)


@router.get("/documents/{document_id}/text")
def document_text(request: Request, document_id: str):
    return library(request).document_text(document_id)


@router.put("/documents/{document_id}")
def replace_document(request: Request, document_id: str, file: UploadFile = File(...)):
    return library(request).upload(
        file.filename or "", file.file.read(MAX_FILE_BYTES + 1), replaces=document_id,
    )


@router.post("/documents/{document_id}/retry")
def retry_document(request: Request, document_id: str):
    library(request).retry(document_id)
    return {"queued": True}


@router.delete("/documents/{document_id}")
def delete_document(request: Request, document_id: str):
    library(request).delete_document(document_id)
    return {"deleted": True}
