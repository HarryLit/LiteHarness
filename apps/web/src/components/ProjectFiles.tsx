import { useEffect, useState } from "react";
import { Select } from "antd";
import { ArrowLeft, Download, File, Folder, LoaderCircle, RefreshCw } from "lucide-react";
import { api, type Project } from "../api";
import Modal from "./Modal";

export type ClientEnvironment = { access: "local" | "remote"; native_open: boolean; native_picker: boolean; host_label: string };
export function useClientEnvironment() {
  const [environment, setEnvironment] = useState<ClientEnvironment>({ access: "remote", native_open: false, native_picker: false, host_label: "服务器" });
  useEffect(() => {
    const controller = new AbortController();
    void api<ClientEnvironment>("/api/files/environment", { signal: controller.signal }).then(setEnvironment).catch(() => undefined);
    return () => controller.abort();
  }, []);
  return environment;
}

type Entry = { name: string; path: string; directory: boolean; blocked: boolean; size: number | null };
type Listing = { roots: string[]; root_index: number; path: string; absolute_path: string; entries: Entry[]; truncated: boolean };
type Preview = { name: string; path: string; text: string; binary: boolean; truncated: boolean; size: number };
export function folderName(path: string) { return path.replace(/[\\/]+$/, "").split(/[\\/]/).pop() || path; }
function fileSize(size: number | null) {
  if (size === null) return "";
  return size < 1024 ? `${size} B` : size < 1024 * 1024 ? `${(size / 1024).toFixed(1)} KB` : `${(size / 1024 / 1024).toFixed(1)} MB`;
}

export default function ProjectFiles({ project, onClose }: { project: Project; onClose: () => void }) {
  const [root, setRoot] = useState(0);
  const [path, setPath] = useState("");
  const [address, setAddress] = useState("");
  const [listing, setListing] = useState<Listing | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [revision, setRevision] = useState(0);
  const base = `/api/files/projects/${encodeURIComponent(project.id)}`;
  async function downloadDesktopFile(url: string, name: string) {
    try {
      const response = await fetch(url);
      if (!response.ok) throw new Error("下载失败，请重试。");
      const objectUrl = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = objectUrl; link.download = name; link.click();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "下载失败。");
    }
  }
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError(""); setListing(null); setSelected(null); setPreview(null);
    void api<Listing>(`${base}?${new URLSearchParams({ root_index: String(root), path })}`, { signal: controller.signal })
      .then((value) => { if (!controller.signal.aborted) { setListing(value); setAddress(value.path); } })
      .catch((failure) => { if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : String(failure)); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [base, root, path, revision]);
  useEffect(() => {
    if (!selected) return;
    const controller = new AbortController();
    setPreview(null); setError("");
    void api<Preview>(`${base}/content?${new URLSearchParams({ root_index: String(root), path: selected })}`, { signal: controller.signal })
      .then((value) => { if (!controller.signal.aborted) setPreview(value); }).catch((failure) => { if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : String(failure)); });
    return () => controller.abort();
  }, [base, root, selected]);
  return <Modal title={`文件目录 · ${project.name}`} onClose={onClose} className="project-files-modal">
    <div className="project-files-content">
      <div className="project-files-toolbar">
        <Select aria-label="浏览项目文件夹" value={root} onChange={(value) => { setRoot(value); setPath(""); }}
          getPopupContainer={(trigger) => trigger.closest("dialog") ?? document.body}
          options={(listing?.roots ?? project.effective_folders).map((folder, index) => ({ value: index, label: `${folderName(folder)}${index === 0 ? " · 主要" : ""}`, title: folder }))} />
        <button className="icon-button" aria-label="刷新文件目录" onClick={() => setRevision((value) => value + 1)}><RefreshCw size={16} /></button>
      </div>
      <p className="project-files-root">{listing?.roots[root] ?? project.effective_folders[root]}</p>
      <form className="project-files-address" onSubmit={(event) => { event.preventDefault(); setPath(address); }}>
        <button className="icon-button" type="button" aria-label="上一级目录" disabled={!path} onClick={() => setPath((listing?.path ?? "").split("/").slice(0, -1).join("/"))}><ArrowLeft size={16}/></button>
        <label htmlFor="project-relative-path">相对路径</label><input id="project-relative-path" value={address} onChange={(event) => setAddress(event.target.value)} placeholder="/" />
        <button type="submit" className="secondary-button">前往</button>
      </form>
      {error && <p className="error-text" role="alert">{error}</p>}
      {loading && <p role="status"><LoaderCircle className="spin" size={16}/>正在读取目录…</p>}
      {selected ? <div className="project-file-preview">
        <div className="project-file-preview-heading"><button className="secondary-button" onClick={() => setSelected(null)}>返回文件列表</button>
          <strong>{preview?.name ?? folderName(selected)}</strong>
          <a className="secondary-button" href={`${base}/download?${new URLSearchParams({ root_index: String(root), path: selected })}`} download
            onClick={(event) => {
              if (import.meta.env.MODE === "desktop") {
                event.preventDefault();
                void downloadDesktopFile(event.currentTarget.href, preview?.name ?? folderName(selected));
              }
            }}><Download size={15}/>下载</a>
        </div>
        {!preview && !error ? <p role="status">正在读取文件…</p> : preview?.binary ? <p>此文件无法作为文本预览，可下载后查看。{fileSize(preview.size)}</p> : preview && <>
          <pre aria-label="文件内容">{preview.text || "（空文件）"}</pre>
          {preview.truncated && <p>仅预览前 256 KB，下载可查看完整文件。</p>}
        </>}
      </div> : listing && <>
        <div className="project-file-list" aria-label="项目文件列表">
          {!listing.entries.length && <p className="project-directory-empty">此文件夹为空</p>}
          {listing.entries.map((entry) => <button key={entry.path} className="project-file-entry" disabled={entry.blocked}
            title={entry.blocked ? "目标不可访问或位于项目文件夹之外" : entry.name}
            onClick={() => entry.directory ? setPath(entry.path) : setSelected(entry.path)}>
            {entry.directory ? <Folder size={18}/> : <File size={18}/>}<span>{entry.name}</span><small>{entry.blocked ? "不可访问" : entry.directory ? "文件夹" : fileSize(entry.size)}</small>
          </button>)}
        </div>
        {listing.truncated && <p>目录条目较多，仅显示前 1000 项；可输入相对路径前往子目录。</p>}
      </>}
    </div>
  </Modal>;
}
