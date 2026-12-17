import { useEffect, useState } from "react";
import { ArrowUp, ChevronRight, File, Folder, HardDrive, Search } from "lucide-react";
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
  }, [root, path, mode, query]);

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
  return <Modal title={mode === "directory" ? "选择服务器文件夹" : "选择服务器文件"} onClose={onClose} className="host-picker-modal">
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
        {directory?.entries.map((entry) => <button type="button" className="host-picker-entry" key={entry.path}
          aria-pressed={entry.kind === "file" ? selectedFile?.path === entry.path : undefined}
          onClick={() => entry.kind === "directory" && root ? navigate(root, entry.path) : setSelectedFile(entry)}>
          {entry.kind === "directory" ? <Folder size={18} aria-hidden="true"/> : <File size={18} aria-hidden="true"/>}
          <span>{entry.name}</span>
          {entry.kind === "directory" && <ChevronRight size={16} aria-hidden="true"/>}
        </button>)}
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
  </Modal>;
}
