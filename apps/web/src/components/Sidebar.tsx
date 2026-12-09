import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import {
  LoaderCircle,
  LibraryBig,
  MessageSquare,
  PencilLine,
  Plus,
  Settings,
  Trash2,
  FolderOpen,
  ChevronDown,
  Search,
  PanelLeft,
} from "lucide-react";
import type { Thread, Project } from "../api";
import ProjectPicker from "./ProjectPicker";
import { useClientEnvironment } from "./ProjectFiles";
import { isActive } from "../useChat";

export default function Sidebar({
  inert,
  threads,
  selected,
  unread,
  loading,
  connected,
  onSearch, onCollapse,
  onSelect,
  onNew,
  onRename,
  onDelete,
  onSettings,
  settingsActive,
  onLibraries, librariesActive,
  projects, onProject, onSaveProject,
}: {
  inert?: boolean;
  threads: Thread[];
  selected: string | null;
  unread: string[];
  loading: boolean;
  connected: boolean;
  onSearch: () => void; onCollapse: () => void;
  onSelect: (id: string) => void;
  onNew: () => void;
  onRename: (thread: Thread) => void;
  onDelete: (thread: Thread) => void;
  onSettings: () => void;
  settingsActive: boolean;
  onLibraries: () => void;
  librariesActive: boolean;
  projects: Project[];
  onProject: (value: string) => void;
  onSaveProject: (name: string, id?: string, folders?: string[]) => Promise<Project>;
}) {
  const [menu, setMenu] = useState<{ thread: Thread; x: number; y: number } | null>(null);
  const [projectsOpen, setProjectsOpen] = useState(true);
  const [conversationsOpen, setConversationsOpen] = useState(true);
  const [selectedLocation, setSelectedLocation] = useState<{ id: string; section: "project" | "conversation" } | null>(null);
  const environment = useClientEnvironment();
  useEffect(() => {
    if (!menu) return;
    const close = () => setMenu(null);
    const key = (event: KeyboardEvent) => { if (event.key === "Escape") close(); };
    window.addEventListener("pointerdown", close);
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    window.addEventListener("keydown", key);
    return () => {
      window.removeEventListener("pointerdown", close);
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("resize", close);
      window.removeEventListener("keydown", key);
    };
  }, [menu]);
  const [expanded, setExpanded] = useState<Record<string, boolean>>(() => {
    try { return JSON.parse(localStorage.getItem("liteharness.expandedProjects") ?? "{}"); } catch { return {}; }
  });
  const selectedProject = threads.find((thread) => thread.id === selected)?.project_id;
  useEffect(() => {
    if (selectedProject && selectedProject !== "default") setExpanded((items) => ({...items, [selectedProject]:true}));
  }, [selected, selectedProject]);
  function toggleProject(id: string) {
    setExpanded((items) => {
      const next = {...items, [id]:!items[id]};
      try { localStorage.setItem("liteharness.expandedProjects", JSON.stringify(next)); } catch {}
      return next;
    });
  }
  async function saveProject(name: string, id?: string, folders?: string[]) {
    const result = await onSaveProject(name, id, folders);
    setExpanded((items) => ({...items, [result.id]:true}));
    return result;
  }
  function threadRow(thread: Thread, section: "project" | "conversation") {
    const active = selected === thread.id && (selectedLocation?.id === selected ? selectedLocation.section === section : section === "conversation");
    return <div key={thread.id} className={`thread-row ${active ? "selected" : ""}`}
      onContextMenu={(event) => {
        event.preventDefault();
        setMenu({thread, x:Math.max(8, Math.min(event.clientX, window.innerWidth-168)), y:Math.max(8, Math.min(event.clientY, window.innerHeight-145))});
      }}>
      <button className="thread" aria-current={active ? "page" : undefined} onClick={() => { setSelectedLocation({id:thread.id, section}); onSelect(thread.id); }}>
        <span className="thread-title">{thread.title}</span>
        {isActive(thread) ? <LoaderCircle size={13} className="spin" /> : unread.includes(thread.id) && <span className="unread-dot" aria-label="有新回复" />}
      </button>
    </div>;
  }
  return (
    <aside className="sidebar" inert={inert}>
      <div className="brand">
        <span className="brand-mark">L</span>
        <span>LiteHarness</span>
      </div>
      <div className="mobile-sidebar-tools"><button className="icon-button" aria-label="关闭侧栏" onClick={onCollapse}><PanelLeft size={18}/></button><button className="icon-button" aria-label="全局搜索" onClick={onSearch}><Search size={18}/></button></div>
      <button
        className="new-thread"
        onClick={onNew}
      >
        <Plus size={17} />
        新建对话
      </button>
      <nav className="thread-list" aria-label="会话列表">
        <div className="project-list-heading"><h2><button className="sidebar-section-toggle" aria-expanded={projectsOpen} onClick={() => setProjectsOpen(!projectsOpen)}>项目<ChevronDown size={14} className={projectsOpen ? "expanded" : ""}/></button></h2><ProjectPicker onSave={saveProject} environment={environment} /></div>
        <div className={`sidebar-section-content ${projectsOpen ? "expanded" : ""}`} aria-hidden={!projectsOpen} inert={!projectsOpen}><div>
        {projects.filter((p) => p.id !== "default").map((project) => {
          const items = threads.filter((thread) => thread.project_id === project.id);
          const open = Boolean(expanded[project.id]);
          return <section className="sidebar-project" key={project.id}>
            <div className="project-tree-row">
              <button className="project-tree-toggle" aria-label={`项目 ${project.name}`} aria-expanded={open} onClick={() => toggleProject(project.id)}>
                <FolderOpen size={16}/><span>{project.name}</span>
              </button>
              <div className="project-tree-actions">
                <Tooltip title="新建对话"><button className="icon-button" aria-label={`在项目 ${project.name} 中新建对话`} onClick={() => onProject(project.id)}><Plus size={14}/></button></Tooltip>
                <ProjectPicker project={project} onSave={saveProject} environment={environment} />
              </div>
            </div>
            <div className={`project-tree-children ${open ? "expanded" : ""}`} aria-hidden={!open} inert={!open}>
              <div>{items.map((thread) => threadRow(thread, "project"))}{!items.length && <button className="project-empty" aria-label={`空项目 ${project.name}，打开对话`} onClick={() => onProject(project.id)}>空</button>}</div>
            </div>
          </section>;
        })}
        </div></div>
        <section className="thread-group sidebar-conversations" aria-label="对话">
          <h2><button className="sidebar-section-toggle" aria-expanded={conversationsOpen} onClick={() => setConversationsOpen(!conversationsOpen)}>对话<ChevronDown size={14} className={conversationsOpen ? "expanded" : ""}/></button></h2>
          <div className={`sidebar-section-content ${conversationsOpen ? "expanded" : ""}`} aria-hidden={!conversationsOpen} inert={!conversationsOpen}><div>
            {loading && !threads.length && <div className="sidebar-loading"><LoaderCircle size={15} className="spin"/>加载会话…</div>}
            {threads.map((thread) => threadRow(thread, "conversation"))}
            {!loading && !threads.length && <div className="no-threads"><MessageSquare size={23}/><span>发送第一条消息后，对话会保存在这里</span></div>}
          </div></div>
        </section>
      </nav>
      {menu && createPortal(
        <div className="thread-context-menu" role="menu" style={{ left: menu.x, top: menu.y }} onPointerDown={(event) => event.stopPropagation()}>
          <button role="menuitem" onClick={() => { setMenu(null); onRename(menu.thread); }}><PencilLine size={15} />重命名</button>
          <button role="menuitem" onClick={() => { setMenu(null); onDelete(menu.thread); }}><Trash2 size={15} />删除</button>
        </div>, document.body,
      )}
      <div className="sidebar-modules">
        <button className="sidebar-library" onClick={onLibraries} aria-current={librariesActive ? "page" : undefined}>
          <LibraryBig size={16} />资料库
        </button>
      </div>
      <Tooltip title="设置"><button className={`sidebar-settings ${settingsActive ? "active" : ""}`} onClick={onSettings} aria-label="设置" aria-current={settingsActive ? "page" : undefined}>
        <Settings size={17} />
      </button></Tooltip>
      {!connected && <div className="sidebar-footer">
        <span className="local-dot disconnected" />
        等待连接后端
      </div>}
    </aside>
  );
}
import { Tooltip } from "antd";
