import { useEffect, useState } from "react";
import { ArrowUp, ChevronRight, File, Folder, FolderPlus, HardDrive, Pencil, Search, Trash2 } from "lucide-react";
import { api } from "../api";
import Modal from "./Modal";
import "./HostFilePicker.css";

type Root = { id: number; name: string; path: string };
type Entry = { name: string; path: string; absolute_path: string; kind: "file" | "directory" };
type Directory = { path: string; absolute_path: string; entries: Entry[]; truncated: boolean };

export default function HostFilePicker({ mode, onSelect, onClose }: {
  mode: "file" | "directory";
  onSelect: (absolutePath: string) => void;
  onClose: () => void;
}) {
  const [roots, setRoots] = useState<Root[]>([]);
  const [root, setRoot] = useState<Root>();
  const [path, setPath] = useState("");
  const [directory, setDirectory] = useState<Directory>();
  const [selectedFile, setSelectedFile] = useState<Entry>();
  const [filter, setFilter] = useState("");
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const [action, setAction] = useState<{ kind: "create" | "rename" | "delete"; entry?: Entry }>();
  const [name, setName] = useState("");
  const [actionError, setActionError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    api<Root[]>("/api/host-file-picker/roots", { signal: controller.signal }).then((items) => {
      if (controller.signal.aborted) return;
      setRoots(items);
      setRoot(items[0]);
      if (!items.length) setLoading(false);
    }).catch((failure: Error) => {
      if (controller.signal.aborted) return;
      setError(failure.message);
      setLoading(false);
    });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!root) return;
    const controller = new AbortController();
    const params = new URLSearchParams({ root_id: String(root.id), path, mode, query });
    api<Directory>(`/api/host-file-picker/directory?${params}`, { signal: controller.signal })
      .then((result) => {
        if (!controller.signal.aborted) setDirectory(result);
      }).catch((failure: Error) => {
        if (!controller.signal.aborted) setError(failure.message);
      }).finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [root, path, mode, query, revision]);

  function openAction(kind: "create" | "rename" | "delete", entry?: Entry) {
    setName(kind === "rename" ? entry?.name ?? "" : "");
    setActionError("");
    setAction({ kind, entry });
  }

  async function submitAction(event: React.FormEvent) {
    event.preventDefault();
    if (!action || !root || busy) return;
    setBusy(true);
    setActionError("");
    try {
      await api("/api/host-file-picker/folders", {
        method: action.kind === "create" ? "POST" : action.kind === "rename" ? "PATCH" : "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ root_id: root.id, path: action.kind === "create" ? path : action.entry?.path, name }),
      });
      setAction(undefined);
      setSelectedFile(undefined);
      setError("");
      setRevision((value) => value + 1);
    } catch (failure) {
      setActionError(failure instanceof Error ? failure.message : "操作失败。");
    } finally {
      setBusy(false);
    }
  }

  function resetListing() {
    setDirectory(undefined);
    setSelectedFile(undefined);
    setError("");
    setLoading(true);
  }

  function navigate(nextRoot: Root, nextPath = "") {
    if (nextRoot.id === root?.id && nextPath === path && !query) return;
    resetListing();
    setRoot(nextRoot);
    setPath(nextPath);
    setFilter("");
    setQuery("");
  }

  const parts = (directory?.path ?? path).split("/").filter(Boolean);
  const chosenPath = mode === "directory" ? directory?.absolute_path : selectedFile?.absolute_path;
  return <><Modal title={mode === "directory" ? "选择服务器文件夹" : "选择服务器文件"} onClose={onClose} className="host-picker-modal">
    <div className="host-picker">
      <div className="host-picker-locations" role="group" aria-label="浏览位置">
        {roots.map((item) => <button type="button" key={item.id} aria-pressed={root?.id === item.id} onClick={() => navigate(item)}>
          <HardDrive size={16} aria-hidden="true"/><span>{item.path}</span>
        </button>)}
      </div>
      <div className="host-picker-toolbar">
        <button type="button" className="icon-button" aria-label="上一级" disabled={!parts.length} onClick={() => root && navigate(root, parts.slice(0, -1).join("/"))}><ArrowUp size={18}/></button>
        <nav className="host-picker-breadcrumbs" aria-label="当前目录">
          {root && <button type="button" onClick={() => navigate(root)}>{root.name}</button>}
          {parts.map((part, index) => <span key={index}><ChevronRight size={14} aria-hidden="true"/><button type="button" onClick={() => root && navigate(root, parts.slice(0, index + 1).join("/"))}>{part}</button></span>)}
        </nav>
        {root?.id === 0 && <button type="button" className="secondary-button host-picker-create" disabled={!directory || loading} onClick={() => openAction("create")}><FolderPlus size={16}/>新建文件夹</button>}
        <form className="host-picker-search" onSubmit={(event) => {
          event.preventDefault();
          if (!root || filter.trim() === query) return;
          resetListing();
          setQuery(filter.trim());
        }}>
          <input aria-label="筛选当前目录" placeholder="筛选名称" value={filter} maxLength={255} onChange={(event) => setFilter(event.target.value)}/>
          <button type="submit" className="icon-button" aria-label="筛选"><Search size={16}/></button>
        </form>
      </div>
      <div className="host-picker-list" aria-busy={loading}>
        {loading && <p role="status">正在读取文件夹…</p>}
        {error && <p role="alert">{error}</p>}
        {!loading && !error && !directory && <p>没有可浏览的服务器目录</p>}
        {directory && !directory.entries.length && <p>{query ? "没有匹配项" : mode === "directory" ? "没有子文件夹" : "文件夹为空"}</p>}
        {directory?.entries.map((entry) => <div className="host-picker-row" key={entry.path}><button type="button" className="host-picker-entry"
          aria-pressed={entry.kind === "file" ? selectedFile?.path === entry.path : undefined}
          onClick={() => entry.kind === "directory" && root ? navigate(root, entry.path) : setSelectedFile(entry)}>
          {entry.kind === "directory" ? <Folder size={18} aria-hidden="true"/> : <File size={18} aria-hidden="true"/>}
          <span>{entry.name}</span>
          {entry.kind === "directory" && <ChevronRight size={16} aria-hidden="true"/>}
        </button>{root?.id === 0 && entry.kind === "directory" && <div className="host-picker-entry-actions">
          <button type="button" className="icon-button" aria-label={`重命名 ${entry.name}`} onClick={() => openAction("rename", entry)}><Pencil size={16}/></button>
          <button type="button" className="icon-button" aria-label={`删除 ${entry.name}`} onClick={() => openAction("delete", entry)}><Trash2 size={16}/></button>
        </div>}</div>)}
        {directory?.truncated && <p>显示前 500 项，可按名称筛选。</p>}
      </div>
      <div className="host-picker-footer">
        <span className="host-picker-path">{chosenPath ?? directory?.absolute_path}</span>
        <div className="modal-actions">
          <button type="button" className="secondary-button" onClick={onClose}>取消</button>
          <button type="button" className="primary-button" disabled={!chosenPath} onClick={() => chosenPath && onSelect(chosenPath)}>{mode === "directory" ? "选择此文件夹" : "选择文件"}</button>
        </div>
      </div>
    </div>
  </Modal>
  {action && <Modal title={action.kind === "create" ? "新建文件夹" : action.kind === "rename" ? "重命名文件夹" : "删除文件夹"} onClose={() => { if (!busy) setAction(undefined); }}>
    <form className={action.kind === "delete" ? undefined : "rename-form"} onSubmit={submitAction}>
      {action.kind === "delete" ? <p>确定删除文件夹「{action.entry?.name}」及其中所有内容吗？此操作无法撤销。</p> : <><label htmlFor="host-picker-folder-name">文件夹名称</label><input id="host-picker-folder-name" data-autofocus value={name} maxLength={255} onChange={(event) => setName(event.target.value)} /></>}
      {actionError && <p role="alert">{actionError}</p>}
      <div className="modal-actions"><button type="button" className="secondary-button" disabled={busy} onClick={() => setAction(undefined)}>取消</button><button type="submit" className="primary-button" disabled={busy || (action.kind !== "delete" && !name.trim())}>{action.kind === "delete" ? "确认删除" : "保存"}</button></div>
    </form>
  </Modal>}</>;
}
