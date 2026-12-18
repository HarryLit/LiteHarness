import { useRef, useState } from "react";
import { FileText, Plus, X } from "lucide-react";
import { createClientId } from "../clientId";
import Modal from "./Modal";

export type PendingLibraryFile = { file: File; note: string };
export type LibraryUploadResult = { name: string; error?: string };
const formats = /\.(txt|md|markdown|pdf|docx)$/i;

function fileError(file: File) {
  if (!formats.test(file.name)) return "不支持此文件格式";
  if (file.size > 5 * 1024 * 1024) return "单个文件不能超过 5 MB";
  return "";
}

export default function LibraryUploadDialog({ files, projectName, busy, onUpload, onClose }: {
  files: File[];
  projectName: string;
  busy: boolean;
  onUpload: (files: PendingLibraryFile[]) => Promise<LibraryUploadResult[]>;
  onClose: () => void;
}) {
  const [items, setItems] = useState(() => files.map((file) => ({ id: createClientId(), file, note: "", error: "" })));
  const [error, setError] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const tooMany = items.length > 20;
  const invalid = items.some((item) => fileError(item.file));

  async function submit() {
    if (busy || !items.length || tooMany || invalid) return;
    setError("");
    try {
      const results = await onUpload(items);
      const failed = items.flatMap((item, index) => results[index]?.error
        ? [{ ...item, error: results[index].error! }] : []);
      if (failed.length) setItems(failed);
      else onClose();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "上传失败，请重试。");
    }
  }

  return <Modal title="确认上传资料" className="library-upload-modal" onClose={() => { if (!busy) onClose(); }}>
    <div className="library-upload-summary"><span>{items.length} 个文件 · {projectName}</span>
      <button className="secondary-button" disabled={busy} onClick={() => input.current?.click()}><Plus size={16} />继续添加</button>
      <input ref={input} hidden type="file" multiple accept=".txt,.md,.markdown,.pdf,.docx" aria-label="继续选择资料文件" onChange={(event) => {
        const added = Array.from(event.currentTarget.files ?? []);
        setItems((previous) => [...previous, ...added.map((file) => ({ id: createClientId(), file, note: "", error: "" }))]);
        event.currentTarget.value = "";
      }} />
    </div>
    <p className="library-upload-hint">确认后上传，可为每个文件填写备注。每批最多 20 个，单个文件不超过 5 MB。</p>
    {tooMany && <p className="library-error" role="alert">每批最多上传 20 个文件，请移除多余文件。</p>}
    {error && <p className="library-error" role="alert">{error}</p>}
    <ul className="library-upload-list" aria-label="待上传的文件">{items.map((item) => <li key={item.id}>
      <div className="library-upload-file"><FileText size={18} /><strong>{item.file.name}</strong>
        <span>{Math.max(1, Math.ceil(item.file.size / 1024))} KB</span>
        <button className="icon-button" aria-label={`移除 ${item.file.name}`} disabled={busy}
          onClick={() => setItems((previous) => previous.filter((entry) => entry.id !== item.id))}><X size={17} /></button>
      </div>
      <label>备注<textarea value={item.note} maxLength={2000} rows={2} placeholder="补充文件用途或说明（可选）"
        aria-label={`备注 ${item.file.name}`} disabled={busy} onChange={(event) => {
          const note = event.target.value;
          setItems((previous) => previous.map((entry) => entry.id === item.id ? { ...entry, note } : entry));
        }} /></label>
      {(fileError(item.file) || item.error) && <p className="library-error" role="alert">{fileError(item.file) || item.error}</p>}
    </li>)}</ul>
    {!items.length && <p className="library-upload-empty">还没有文件，点击“继续添加”选择资料。</p>}
    <div className="modal-actions"><button className="secondary-button" disabled={busy} onClick={onClose}>取消</button>
      <button className="primary-button" disabled={busy || !items.length || tooMany || invalid} onClick={() => void submit()}>{busy ? "正在上传…" : "确认上传"}</button></div>
  </Modal>;
}
