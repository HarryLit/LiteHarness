import { useEffect, useRef, useState } from "react";
import { FileText, LoaderCircle, Search, Upload, X } from "lucide-react";
import { Select } from "antd";
import { api, type Project } from "../api";
import Modal from "./Modal";
import LibraryPreview from "./LibraryPreview";
import LibraryUploadDialog, { type PendingLibraryFile, type LibraryUploadResult } from "./LibraryUploadDialog";
import { sourcePosition, type LibrarySource } from "./LibrarySources";
import "./LibraryPage.css";

type LibraryDocument = {
  id: string;
  name: string;
  status: "pending" | "parsing" | "indexing" | "available" | "stale" | "failed" | "deleting";
  error: string | null;
  project_id: string | null;
  note: string;
};
type Dialog =
  | { kind: "upload"; files: File[] }
  | { kind: "delete"; document: LibraryDocument }
  | { kind: "replace"; document: LibraryDocument }
  | { kind: "project"; document: LibraryDocument }
  | { kind: "note"; document: LibraryDocument }
  | { kind: "reindex"; onlyStale: boolean }
  | { kind: "preview"; name: string; text: string; description?: string };

const statuses: Record<LibraryDocument["status"], string> = {
  pending: "等待处理",
  parsing: "正在读取",
  indexing: "正在建立索引",
  available: "可用",
  stale: "待更新索引",
  failed: "读取失败",
  deleting: "待完成删除",
};

const path = "/api/library";
const fileFormats = ".txt,.md,.markdown,.pdf,.docx";
const message = (error: unknown) => error instanceof Error ? error.message : "操作失败，请重试。";
const score = (value: number | null | undefined, decimals = 4) => typeof value === "number" && Number.isFinite(value) ? value.toFixed(decimals) : "—";

export default function LibraryPage({ projects }: { projects: Project[] }) {
  const [loaded, setLoaded] = useState(false);
  const [documents, setDocuments] = useState<LibraryDocument[]>([]);
  const [revision, setRevision] = useState(0);
  const [filter, setFilter] = useState("");
  const [remoteError, setRemoteError] = useState("");
  const [actionError, setActionError] = useState("");
  const [notice, setNotice] = useState("");
  const [retrievalMode, setRetrievalMode] = useState<string | null>(null);
  const [retrievalError, setRetrievalError] = useState("");
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<LibrarySource[] | null>(null);
  const [searching, setSearching] = useState(false);
  const [busy, setBusy] = useState(false);
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [replacement, setReplacement] = useState<File | null>(null);
  const [uploadProject, setUploadProject] = useState<string | undefined>();
  const [editProject, setEditProject] = useState<string | undefined>();
  const [editNote, setEditNote] = useState("");
  const [searchProject, setSearchProject] = useState<string | undefined>();
  const projectOptions = projects.filter((project) => project.id !== "default").map((project) => ({ value: project.id, label: project.name }));
  const ownershipOptions = [{ value: "", label: "全局" }, ...projectOptions];
  const projectName = (id: string | null) => id && id !== "default" ? (projects.find((project) => project.id === id)?.name ?? "项目不可用") : "全局";
  const input = useRef<HTMLInputElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  const availableCount = documents.filter((item) => item.status === "available").length;
  const staleCount = documents.filter((item) => item.status === "stale").length;
  const visible = documents.filter((item) => item.name.toLowerCase().includes(filter.trim().toLowerCase()));

  useEffect(() => {
    const controller = new AbortController();
    void api<{ default_mode: string; error: string | null }>(`${path}/retrieval`, { signal: controller.signal })
      .then((options) => { setRetrievalMode(options.default_mode); setRetrievalError(options.error ?? ""); })
      .catch(() => undefined);
    return () => controller.abort();
  }, []);


  useEffect(() => {
    const controller = new AbortController();
    let timer: number | undefined;
    const options = { signal: controller.signal };

    async function load() {
      try {
        const items = await api<LibraryDocument[]>(`${path}/documents`, options);
        if (controller.signal.aborted) return;
        setLoaded(true);
        setDocuments(items);
        setRemoteError("");
        if (items.some((item) => ["pending", "parsing", "indexing"].includes(item.status))) {
          timer = window.setTimeout(load, 900);
        }
      } catch (error) {
        if (!controller.signal.aborted) setRemoteError(message(error));
      }
    }

    void load();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [revision]);

  async function run(operation: () => Promise<void>, refresh = true) {
    setBusy(true);
    setActionError("");
    setNotice("");
    try {
      await operation();
    } catch (error) {
      setActionError(message(error));
    } finally {
      setBusy(false);
      if (refresh) setRevision((previous) => previous + 1);
    }
  }

  function openDialog(next: Dialog) {
    setActionError("");
    setDialog(next);
    if (next.kind === "replace") setReplacement(null);
    if (next.kind === "project") setEditProject(next.document.project_id === "default" ? undefined : next.document.project_id ?? undefined);
    if (next.kind === "note") setEditNote(next.document.note ?? "");
  }

  function remove(document: LibraryDocument) {
    void run(async () => {
      await api(`${path}/documents/${document.id}`, { method: "DELETE" });
      setHits(null);
      setDialog(null);
    });
  }

  async function upload(files: PendingLibraryFile[]) {
    const body = new FormData();
    if (uploadProject) body.set("project_id", uploadProject);
    for (const item of files) body.append("files", item.file);
    body.set("notes", JSON.stringify(files.map((item) => item.note)));
    setBusy(true);
    setNotice("");
    try {
      const results = await api<LibraryUploadResult[]>(`${path}/documents`, { method: "POST", body });
      const failed = results.filter((item) => item.error);
      const added = results.length - failed.length;
      if (added) setNotice(`已添加 ${added} 个文件`);
      setRevision((previous) => previous + 1);
      return results;
    } finally {
      setBusy(false);
    }
  }

  function replaceFile(document: LibraryDocument) {
    if (!replacement) return;
    const body = new FormData();
    body.set("file", replacement);
    void run(async () => {
      await api(`${path}/documents/${document.id}`, { method: "PUT", body });
      setHits(null);
      setDialog(null);
      setNotice("已提交新文件");
    });
  }

  function preview(document: Pick<LibraryDocument, "id">) {
    void run(async () => {
      const item = await api<{ name: string; text: string }>(`${path}/documents/${document.id}/text`);
      openDialog({ kind: "preview", ...item });
    }, false);
  }

  return (
    <section className="library-page" aria-labelledby="library-heading">
      <header className="library-header">
        <div>
          <h1 id="library-heading">资料库</h1>
          {loaded && <p>{documents.length} 个文件</p>}
        </div>
        <div className="library-upload-actions">
          <label className="library-project-field">上传归属
            <Select aria-label="上传归属" value={uploadProject ?? ""} options={ownershipOptions}
              disabled={busy} onChange={(value) => setUploadProject(value || undefined)} />
          </label>
          <button className="primary-button" disabled={busy || !loaded} onClick={() => input.current?.click()}><Upload size={16} />添加文件</button>
        </div>
      </header>
      <input ref={input} hidden type="file" multiple accept={fileFormats} aria-label="选择资料文件" onChange={(event) => {
        const files = Array.from(event.currentTarget.files ?? []);
        if (files.length) openDialog({ kind: "upload", files });
        event.currentTarget.value = "";
      }} />
      {remoteError && <p className="library-error" role="alert">{remoteError} <button onClick={() => setRevision((previous) => previous + 1)}>重试</button></p>}
      {!dialog && actionError && <p className="library-error" role="alert">{actionError}</p>}
      {notice && <p className="library-feedback" role="status">{notice}</p>}
      {!loaded && !remoteError && <p role="status">正在加载…</p>}

      {loaded && <>
        <div className="library-toolbar">
          <label className="library-search"><Search size={17} /><input type="search" value={filter} onChange={(event) => setFilter(event.target.value)} placeholder="搜索文件名" aria-label="搜索文件名" /></label>
        </div>
        {visible.length > 0 ? <div className="library-table-scroll" role="region" aria-label="资料文件列表" tabIndex={0}>
          <table className="library-document-table">
            <colgroup><col className="library-name-column" /><col className="library-project-column" /><col /><col className="library-status-column" /><col className="library-actions-column" /></colgroup>
            <thead><tr><th scope="col">文件名</th><th scope="col">项目归属</th><th scope="col">备注</th><th scope="col">状态</th><th scope="col">操作</th></tr></thead>
            <tbody>{visible.map((document) => <tr key={document.id}>
          <td>{["available", "stale"].includes(document.status)
            ? <button type="button" className="library-row-name" disabled={busy} onClick={() => preview(document)} aria-label={`查看 ${document.name}`}><FileText size={18} /><span>{document.name}</span></button>
            : <div className="library-row-name"><FileText size={18} /><span>{document.name}</span></div>}</td>
          <td>{projectName(document.project_id)}</td>
          <td><p className={`library-table-note${document.note ? "" : " empty"}`}>{document.note || "—"}</p></td>
          <td><span className={`library-status ${document.status}`}>{statuses[document.status]}</span>
            {document.error && <p className="library-table-error">{document.error}</p>}
          </td>
          <td><div className="library-row-actions">
            <button disabled={busy || document.status === "deleting"} aria-label={`编辑备注 ${document.name}`}
              onClick={() => openDialog({ kind: "note", document })}>备注</button>
            <button disabled={busy || document.status === "deleting"} aria-label={`更改归属 ${document.name}`}
              onClick={() => openDialog({ kind: "project", document })}>归属</button>
            {["available", "stale", "failed"].includes(document.status) && <button disabled={busy} aria-label={`替换 ${document.name}`} onClick={() => openDialog({ kind: "replace", document })}>替换</button>}
            {document.status === "failed" && <button disabled={busy} aria-label={`重试 ${document.name}`} onClick={() => void run(async () => {
              await api(`${path}/documents/${document.id}/retry`, { method: "POST" });
              setNotice("已重新提交处理");
            })}>重试</button>}
            <button className="library-danger" disabled={busy} aria-label={`删除 ${document.name}`} onClick={() => {
              if (document.status === "deleting") remove(document);
              else openDialog({ kind: "delete", document });
            }}>{document.status === "deleting" ? "重试删除" : "删除"}</button>
          </div></td>
        </tr>)}</tbody></table></div> : <div className="library-empty"><FileText size={26} />
          <h2>{documents.length ? "没有匹配的文件" : "还没有文件"}</h2>
          {!documents.length && <p>支持 TXT、Markdown、文本型 PDF 和 DOCX，单个文件最多 5 MB。</p>}
        </div>}
        <section className="library-retrieval" aria-label="检索测试">
          <h2>检索测试</h2>
          {retrievalError && <p className="library-error">{retrievalError}</p>}
          {(availableCount > 0 || staleCount > 0 || documents.some((item) => item.status === "failed")) && <div className="library-reindex">
            {staleCount > 0 && <span>{staleCount} 个文件需要更新索引</span>}
            {(availableCount > 0 || staleCount > 0) && <button className="primary-button" disabled={busy} onClick={() => openDialog({ kind: "reindex", onlyStale: staleCount > 0 })}>{staleCount > 0 ? "更新索引" : "重新索引"}</button>}
            {documents.some((item) => item.status === "failed") && <button className="secondary-button" disabled={busy} onClick={() => void run(async () => {
              await api(`${path}/retry-failed`, { method: "POST" });
              setNotice("已重新提交失败文件");
            })}>重试失败文件</button>}
          </div>}
          <form className="library-toolbar" onSubmit={(event) => {
            event.preventDefault();
            if (!query.trim() || busy) return;
            setHits(null);
            setSearching(true);
            void run(async () => {
              const params = new URLSearchParams({ q: query.trim() });
              if (!searchProject || searchProject === "global") params.set("scope", searchProject ?? "all");
              else { params.set("scope", "project"); params.set("project_id", searchProject); params.set("include_global", "false"); }
              setHits(await api<LibrarySource[]>(`${path}/search?${params}`));
            }, false).finally(() => setSearching(false));
          }}>
            <label className="library-search"><Search size={17} /><input ref={searchInput} value={query} disabled={searching} maxLength={500} onChange={(event) => setQuery(event.target.value)} placeholder="输入问题或关键词" aria-label="检索词" />{query && <button type="button" className="library-search-clear" aria-label="清空检索词" disabled={searching} onClick={() => { setQuery(""); setHits(null); searchInput.current?.focus(); }}><X size={16} /></button>}</label>
            <Select className="library-scope-select" aria-label="检索范围" value={searchProject} placeholder="全部资料" allowClear disabled={searching}
              options={[{ value: "global", label: "仅全局" }, ...projectOptions]}
              onChange={(value) => { setSearchProject(value); setHits(null); }} />
            <button className="secondary-button" disabled={busy || !query.trim()}>{searching ? "检索中…" : "检索"}</button>
          </form>
          <p className="library-meta">{retrievalMode === 'hybrid' ? '关键词＋语义混合检索' : retrievalMode === 'keyword' ? '关键词检索（未配置向量服务）' : '正在读取检索配置' } · {hits ? `共 ${hits.length} 个结果` : '返回全部命中片段'}</p>
          {searching && <p className="library-search-loading" role="status"><LoaderCircle size={16} className="spin" aria-hidden="true" /> 正在检索资料…</p>}
          {hits && (hits.length
            ? <><div className="library-table-scroll" role="region" aria-label="检索结果列表" tabIndex={0}>
                <table className="library-document-table library-results-table">
                  <colgroup><col className="library-result-name" /><col className="library-result-position" /><col /><col className="library-result-score" /><col className="library-result-similarity" /><col className="library-result-score" /><col className="library-result-action" /></colgroup>
                  <thead><tr><th scope="col">文件名</th><th scope="col">位置</th><th scope="col">内容摘要</th><th scope="col">BM25 分数</th><th scope="col">相似度</th><th scope="col">混合分数（RRF）</th><th scope="col">操作</th></tr></thead>
                  <tbody>{hits.map((hit) => <tr key={hit.id}>
                    <td><button type="button" className="library-row-name" disabled={busy} aria-label={`查看 ${hit.name}`} onClick={() => preview({ id: hit.document_id })}><FileText size={18} /><span>{hit.name}</span></button></td>
                    <td>{sourcePosition(hit)}</td>
                    <td><p className="library-hit-excerpt">{hit.text}</p></td>
                    <td className="library-similarity">{score(hit.bm25_score)}</td>
                    <td className="library-similarity">{score(hit.similarity)}</td>
                    <td className="library-similarity">{score(hit.fusion_score, 6)}</td>
                    <td><button type="button" className="library-result-preview" aria-label={`查看片段 ${hit.name} ${sourcePosition(hit)}`} onClick={() => openDialog({ kind: "preview", name: hit.name, text: hit.text, description: sourcePosition(hit) })}>查看片段</button></td>
                  </tr>)}</tbody>
                </table>
              </div><p className="library-result-hint">{retrievalMode === 'keyword'
                ? '当前只计算 BM25 分数。配置向量服务并更新索引后，才会计算相似度和混合分数。'
                : '余弦相似度范围为 [-1, 1]。各项分数越高，相关性越强。“—”表示该项未计算。'}</p></>
            : <p role="status">没有找到相关资料。</p>)}
        </section>
      </>}

      {dialog?.kind === "upload" && <LibraryUploadDialog files={dialog.files} projectName={projectName(uploadProject ?? null)} busy={busy} onUpload={upload} onClose={() => setDialog(null)} />}
      {dialog?.kind === "reindex" && <Modal title={dialog.onlyStale ? "更新索引" : "重新索引"} onClose={() => { if (!busy) setDialog(null); }}>
        <div className="library-dialog">
          <p>{dialog.onlyStale ? "为需要更新索引的文件重建索引？" : "为资料库中已建立索引的文件重新生成索引？"}</p>
          <p className="library-meta">处理期间，相关文件暂时无法被检索。</p>
          {actionError && <p className="library-error" role="alert">{actionError}</p>}
          <div className="modal-actions">
            <button className="secondary-button" disabled={busy} onClick={() => setDialog(null)}>取消</button>
            <button className="primary-button" disabled={busy} onClick={() => void run(async () => {
              await api(`${path}/reindex${dialog.onlyStale ? "?only_stale=true" : ""}`, { method: "POST" });
              setHits(null);
              setDialog(null);
              setNotice("已开始更新索引");
            })}>{dialog.onlyStale ? "确认更新" : "确认重新索引"}</button>
          </div>
        </div>
      </Modal>}
      {dialog?.kind === "note" && <Modal title="编辑资料备注" onClose={() => { if (!busy) setDialog(null); }}>
        <div className="library-dialog library-note-editor">
          <p>{dialog.document.name}</p>
          <label>备注<textarea aria-label="资料备注" value={editNote} maxLength={2000} rows={5} disabled={busy} onChange={(event) => setEditNote(event.target.value)} /></label>
          <p className="library-meta">{editNote.length} / 2000</p>
          {actionError && <p className="library-error" role="alert">{actionError}</p>}
          <div className="modal-actions"><button className="secondary-button" disabled={busy} onClick={() => setDialog(null)}>取消</button>
            <button className="primary-button" disabled={busy} onClick={() => void run(async () => {
              await api(`${path}/documents/${dialog.document.id}/note`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ note: editNote }) });
              setHits(null); setDialog(null); setNotice("已更新资料备注");
            })}>保存备注</button></div>
        </div>
      </Modal>}
      {dialog?.kind === "delete" && <Modal title="删除文件" onClose={() => { if (!busy) setDialog(null); }}>
        <div className="library-dialog">
          <p>删除「{dialog.document.name}」？</p>
          {actionError && <p className="library-error" role="alert">{actionError}</p>}
          <div className="modal-actions"><button className="secondary-button" disabled={busy} onClick={() => setDialog(null)}>取消</button>
            <button className="primary-button" disabled={busy} onClick={() => remove(dialog.document)}>确认删除</button></div>
        </div>
      </Modal>}
      {dialog?.kind === "replace" && <Modal title="替换文件" onClose={() => { if (!busy) setDialog(null); }}>
        <div className="library-dialog">
          <label>选择用于替换「{dialog.document.name}」的新文件
            <input type="file" accept={fileFormats} onChange={(event) => setReplacement(event.target.files?.[0] ?? null)} />
          </label>
          {actionError && <p className="library-error" role="alert">{actionError}</p>}
          <div className="modal-actions"><button className="secondary-button" disabled={busy} onClick={() => setDialog(null)}>取消</button>
            <button className="primary-button" disabled={busy || !replacement} onClick={() => replaceFile(dialog.document)}>确认替换</button></div>
        </div>
      </Modal>}
      {dialog?.kind === "preview" && <LibraryPreview name={dialog.name} text={dialog.text} description={dialog.description} onClose={() => setDialog(null)} />}
      {dialog?.kind === "project" && <Modal title="更改资料归属" onClose={() => { if (!busy) setDialog(null); }}>
        <div className="library-dialog">
          <p>{dialog.document.name}</p>
          <label>归属项目
            <Select aria-label="资料归属项目" value={editProject ?? ""} options={ownershipOptions} disabled={busy}
              getPopupContainer={(trigger) => trigger.parentElement!}
              onChange={(value) => setEditProject(value || undefined)} />
          </label>
          {actionError && <p className="library-error" role="alert">{actionError}</p>}
          <div className="modal-actions"><button className="secondary-button" disabled={busy} onClick={() => setDialog(null)}>取消</button>
            <button className="primary-button" disabled={busy} onClick={() => void run(async () => {
              await api(`${path}/documents/${dialog.document.id}/project`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ project_id: editProject ?? null }) });
              setHits(null); setDialog(null); setNotice("已更新资料归属");
            })}>保存归属</button></div>
        </div>
      </Modal>}
    </section>
  );
}
