import { useRef, useState } from "react";
import { Dropdown, Tooltip } from "antd";
import { Folder, FolderPlus, Lightbulb, Monitor, MoreHorizontal, Plus, X } from "lucide-react";
import { api, type Project } from "../api";
import Modal from "./Modal";
import HostFilePicker from "./HostFilePicker";
import ProjectFiles, { folderName, type ClientEnvironment } from "./ProjectFiles";

export default function ProjectPicker({ project, onSave, environment }: {
  project?: Project;
  onSave: (name: string, id?: string, folders?: string[]) => Promise<Project>;
  environment: ClientEnvironment;
}) {
  const [mode, setMode] = useState<"new" | "edit" | "rename" | null>(null);
  const [folders, setFolders] = useState<string[]>([]);
  const [folderInput, setFolderInput] = useState("");
  const [manual, setManual] = useState(false);
  const [picking, setPicking] = useState(false);
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [browsing, setBrowsing] = useState(false);
  const [hostPicking, setHostPicking] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  function edit(value: "new" | "edit" | "rename") {
    setMode(value); setName(value === "new" ? "" : project!.name); setError("");
    setFolders(value === "new" ? [] : [...project!.folders]); setFolderInput(""); setManual(false);
  }
  function append(path: string) { setFolders((items) => items.includes(path) ? items : [...items, path]); setFolderInput(""); setManual(false); setError(""); }
  async function pick() {
    if (!environment.native_picker) { setHostPicking(true); return; }
    setPicking(true); setError("");
    try { const result = await api<{ path: string | null }>("/api/folders/pick", { method: "POST" }); if (result.path) append(result.path); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "选择文件夹失败"); setManual(true); }
    finally { setPicking(false); }
  }
  async function open() {
    if (!project) return;
    if (!environment.native_open) { setBrowsing(true); return; }
    try { await api(`/api/files/projects/${encodeURIComponent(project.id)}/open`, { method: "POST" }); }
    catch { setBrowsing(true); }
  }
  const close = () => { if (!saving && !picking) setMode(null); };
  return <>
    {project ? <Dropdown trigger={["click"]} placement="bottomRight" menu={{ items: [
      { key: "rename", label: "重命名", onClick: () => edit("rename") },
      { key: "edit", label: "编辑", onClick: () => edit("edit") },
      { key: "open", label: environment.native_open ? "在资源管理器中打开" : "打开文件目录", onClick: () => void open() },
      ...(environment.native_open ? [{ key: "browse", label: "打开文件目录", onClick: () => setBrowsing(true) }] : []),
    ] }}><button ref={trigger} type="button" className="icon-button" aria-label={`项目菜单 ${project.name}`}><MoreHorizontal size={17}/></button></Dropdown>
      : <Tooltip title="新建项目"><button ref={trigger} type="button" className="icon-button" aria-label="新建项目" onClick={() => edit("new")}><Plus size={16}/></button></Tooltip>}
    {mode && <Modal title={mode === "new" ? "创建项目" : mode === "rename" ? "重命名项目" : "编辑项目"} onClose={close} returnTo={trigger.current} className={mode === "rename" ? "" : "project-editor-modal"}>
      <form className={`project-editor ${mode === "rename" ? "project-rename-editor" : ""}`} onSubmit={async (event) => {
        event.preventDefault(); if (!name.trim() || saving || picking || folderInput.trim()) return;
        setSaving(true); setError("");
        try { await onSave(name.trim(), mode === "new" ? undefined : project!.id, mode === "rename" ? undefined : folders); setMode(null); }
        catch (failure) { setError(failure instanceof Error ? failure.message : "保存项目失败。"); }
        finally { setSaving(false); }
      }}>
        <label htmlFor="project-name">项目名称</label>
        <div className="project-name-field"><Folder size={23}/><input id="project-name" data-autofocus value={name} placeholder="为项目起个名字" maxLength={80} disabled={saving} onChange={(event) => setName(event.target.value)} required /></div>
        {mode !== "rename" && <>
          <div className="project-source-heading"><h3>源文件夹</h3><span><Monitor size={17}/>{environment.host_label}</span></div>
          <div className={`project-source-folders ${folders.length ? "" : "empty"}`}>
            {!folders.length && <p>在{environment.native_picker ? "此电脑" : "服务器"}上添加文件夹</p>}
            {folders.map((folder, index) => <div className="project-source-row" key={folder}>
              <Folder size={22}/><div className="project-source-name" title={folder}><strong>{folderName(folder)}</strong><small>{folder}</small></div>
              {index === 0 ? <span className="project-primary-badge">主要</span> : <button type="button" className="project-set-primary" disabled={saving || picking} onClick={() => setFolders((items) => [folder, ...items.filter((item) => item !== folder)])}>设为主要</button>}
              <button type="button" className="icon-button" aria-label={`移除文件夹 ${folder}`} disabled={saving || picking} onClick={() => setFolders((items) => items.filter((item) => item !== folder))}><X size={18}/></button>
            </div>)}
            <button type="button" className="project-add-folder" disabled={saving || picking} onClick={() => void pick()}><FolderPlus size={22}/>{picking ? "请在此电脑选择…" : folders.length ? "添加文件夹" : "添加"}</button>
          </div>
          <div className="project-source-path-entry">
            {manual ? <div className="project-path-input"><label htmlFor="project-folder-path">{environment.native_picker ? "文件夹路径" : "服务器文件夹路径"}</label>
              <input id="project-folder-path" value={folderInput} placeholder="文件夹绝对路径" disabled={saving || picking} onChange={(event) => setFolderInput(event.target.value)} />
              <button type="button" className="secondary-button" disabled={!folderInput.trim() || saving} onClick={() => append(folderInput.trim())}>添加路径</button>
              <button type="button" className="icon-button" aria-label="取消输入路径" onClick={() => { setManual(false); setFolderInput(""); }}><X size={16}/></button>
            </div> : <button type="button" className="project-enter-path" disabled={saving || picking} onClick={() => setManual(true)}>输入文件夹路径</button>}
          </div>
          <div className="project-editor-hint"><Lightbulb size={23}/><p>项目可组织相关对话、文件夹与项目约定。第一个文件夹为主要文件夹，打开资源管理器时使用此位置。未添加时自动创建项目文件夹。</p></div>
          {mode === "edit" && <p className="project-existing-hint">调整文件夹只影响尚未交互的对话；已有对话继续使用原文件夹。移除绑定不会删除文件。</p>}
        </>}
        {error && <p role="alert" className="error-text">{error}</p>}
        <div className="modal-actions"><button type="button" className="secondary-button" disabled={saving || picking} onClick={close}>取消</button><button className="project-submit" disabled={saving || picking || !name.trim() || Boolean(folderInput.trim())}>{saving ? "保存中…" : mode === "new" ? "创建项目" : mode === "rename" ? "保存名称" : "保存更改"}</button></div>
      </form>
    </Modal>}
    {hostPicking && <HostFilePicker mode="directory" onClose={() => setHostPicking(false)} onSelect={(path) => {
      append(path);
      setHostPicking(false);
    }}/>}
    {browsing && project && <ProjectFiles project={project} onClose={() => setBrowsing(false)}/>}
  </>;
}
