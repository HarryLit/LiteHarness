import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router";
import { Select, Tooltip } from "antd";
import {
  Brain,
  ChevronRight,
  LoaderCircle,
  PencilLine,
  Pin,
  PinOff,
  Plus,
  Search,
  Trash2,
} from "lucide-react";
import { api, type Project } from "../api";
import Modal from "./Modal";
import CapabilitySettings from "./CapabilitySettings";
import SettingsNavigation from "./SettingsNavigation";
import MemoryCollectionControls from "./MemoryCollectionControls";
import MemoryIndexControls from "./MemoryIndexControls";
import DesktopSettings, { DesktopServices } from "./DesktopSettings";

type Memory = { id?: string; key: string; content: string; updated_at: string; project_id: string | null;
  manual_group?: string; project_ids?: string[];
  category?: string; state?: string; source_type?: string;
  core_kind?: "manual" | "pinned" | "automatic" | null;
  sources?: { job_id: string; thread_id?: string; message_id?: string; original_text?: string | null }[] };
const memoryCategories: Record<string, string> = { preference: "用户偏好", fact: "长期事实", convention: "项目约定", decision: "项目决策", path: "重要路径" };
const newGroup = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, "0")).join("");

export default function SettingsPage({
  onBack,
  onUpdated,
  projects = [],
}: {
  onBack: () => void;
  onUpdated: () => void;
  projects?: Project[];
}) {
  const tab = useLocation().pathname;
  const [memories, setMemories] = useState<Memory[]>([]);
  const [projectId, setProjectId] = useState("");
  const projectOptions = projects.filter((p) => p.id !== "default").map((p) => ({ value: p.id, label: p.name }));
  const scopeQuery = projectId ? `?${new URLSearchParams({ project_id: projectId })}` : "";
  const memoryList = `/api/memories${scopeQuery ? `${scopeQuery}&` : "?"}include_original=true`;
  const memoryPath = (key: string) => `/api/memories/${encodeURIComponent(key)}${scopeQuery}`;
  const [enabled, setEnabled] = useState(true);
  const [loading, setLoading] = useState(true);
  const [ready, setReady] = useState(false);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [query, setQuery] = useState("");
  const [editor, setEditor] = useState<"new" | Memory | null>(null);
  const [key, setKey] = useState("");
  const [content, setContent] = useState("");
  const [category, setCategory] = useState("preference");
  const [selectedProjects, setSelectedProjects] = useState<string[]>([]);
  const [projectPickerOpen, setProjectPickerOpen] = useState(false);
  const [group, setGroup] = useState("");
  const [formError, setFormError] = useState("");
  const [deleting, setDeleting] = useState<Memory | null>(null);

  async function load() {
    const [settings, items] = await Promise.all([
      api<{ enabled: boolean }>("/api/memory/settings"),
      api<Memory[]>(memoryList),
    ]);
    setEnabled(settings.enabled);
    setMemories(items);
    setReady(true);
  }
  useEffect(() => {
    let active = true;
    setLoading(true); setReady(false); setMemories([]); setError(""); setNotice("");
    Promise.all([
      api<{ enabled: boolean }>("/api/memory/settings"),
      api<Memory[]>(memoryList),
    ])
      .then(([settings, items]) => {
        if (active) {
          setEnabled(settings.enabled);
          setMemories(items);
          setReady(true);
        }
      })
      .catch((failure) => {
        if (active)
          setError(
            failure instanceof Error ? failure.message : "加载设置失败。",
          );
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [memoryList]);
  async function perform(action: () => Promise<void>) {
    setWorking(true);
    setError("");
    setNotice("");
    try {
      await action();
      onUpdated();
    } catch (failure) {
      setError(
        failure instanceof Error ? failure.message : "操作失败，请重试。",
      );
    } finally {
      setWorking(false);
    }
  }
  function setPinned(memory: Memory, pinned: boolean) {
    if (!memory.id) return;
    const id = encodeURIComponent(memory.id);
    const scope = memory.project_id ? `?project_id=${encodeURIComponent(memory.project_id)}` : "";
    void perform(async () => {
      await api(`/api/memory/facts/${id}/pin${scope}`, {
        method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ pinned }),
      });
      await load();
    });
  }
  function edit(memory: "new" | Memory) {
    setEditor(memory);
    setKey(memory === "new" ? "" : memory.key);
    setContent(memory === "new" ? "" : memory.content);
    setCategory(memory === "new" ? "preference" : memory.category ?? "preference");
    setSelectedProjects(memory === "new" ? [] : memory.project_ids ?? (memory.project_id ? [memory.project_id] : []));
    setProjectPickerOpen(false);
    setGroup(memory === "new" ? newGroup() : memory.manual_group ?? newGroup());
    setFormError("");
  }
  async function save() {
    setWorking(true);
    setFormError("");
    setNotice("");
    try {
      const name = key.trim();
      const original = editor && editor !== "new" ? editor : null;
      await api(
        "/api/memory/manual",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ group, key: name, content: content.trim(), category, project_ids: selectedProjects,
            memory_id: original?.id, source_project_id: original?.project_id }),
        },
      );
      setEditor(null);
      setNotice("记忆已保存。");
      onUpdated();
      const destinations = selectedProjects.length ? selectedProjects : [""];
      if (!destinations.includes(projectId)) setProjectId(destinations[0]);
      else await load().catch((failure: Error) => setError(failure.message));
    } catch (failure) {
      setFormError(
        failure instanceof Error ? failure.message : "保存失败，请重试。",
      );
    } finally {
      setWorking(false);
    }
  }
  const needle = query.trim().toLocaleLowerCase();
  const shown = memories.filter((memory) =>
    [memory.key, memory.content, memory.id, ...(memory.sources ?? []).map((source) => source.original_text)]
      .some((value) => value?.toLocaleLowerCase().includes(needle)),
  );
  if (import.meta.env.MODE === "desktop" && ["/settings/desktop", "/settings/desktop/search", "/settings/desktop/embedding"].includes(tab))
    return <section className="settings-page" aria-label="设置"><div className="settings-layout">
      <SettingsNavigation onBack={onBack} tab={tab} />{tab === "/settings/desktop" ? <DesktopSettings /> :
        <DesktopServices key={tab} kind={tab.endsWith("/search") ? "search" : "embedding"} />}
    </div></section>;
  if (tab === "/settings/skills" || tab === "/settings/mcp")
    return (
      <section className="settings-page" aria-label="设置">
        <div className="settings-layout">
          <SettingsNavigation onBack={onBack} tab={tab} />
          <CapabilitySettings
            key={tab}
            kind={tab.endsWith("skills") ? "skills" : "mcp"}
          />
        </div>
      </section>
    );
  return (
    <section className="settings-page" aria-label="设置">
      <div className="settings-layout">
        <SettingsNavigation onBack={onBack} tab={tab} />
        <section className="settings-content" aria-labelledby="memory-heading">
          <div className="settings-intro">
            <h2 id="memory-heading">长期记忆</h2>
          </div>
          {error && (
            <div className="settings-alert" role="alert">
              {import.meta.env.MODE === "desktop" && error === "尚未配置记忆向量模型，请设置 EMBEDDING_PROVIDER。" ? "尚未配置记忆向量模型。" : error}
              {import.meta.env.MODE === "desktop" && /EMBEDDING_PROVIDER|向量模型/.test(error) && <Link className="memory-embedding-link" to="/settings/desktop/embedding">配置向量服务</Link>}
              <button disabled={working} onClick={() => void perform(load)}>
                重新加载
              </button>
            </div>
          )}
          {notice && (
            <p className="settings-notice" role="status">
              {notice}
            </p>
          )}
          <div className="settings-card memory-preferences">
            <div className="memory-setting-row">
              <div>
                <h3>启用长期记忆</h3>
                <p>{enabled ? "可以请助手记住信息，助手也会从新对话中主动记下有用的信息。" : "助手暂停保存和使用记忆，已保存的内容会保留。"}</p>
              </div>
              <button
                role="switch"
                aria-checked={enabled}
                aria-label="启用长期记忆"
                className="settings-switch"
                disabled={!ready || loading || working}
                onClick={() =>
                  void perform(async () => {
                    const result = await api<{ enabled: boolean }>(
                      "/api/memory/settings",
                      {
                        method: "PUT",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ enabled: !enabled }),
                      },
                    );
                    setEnabled(result.enabled);
                  })
                }
              >
                <span />
              </button>
            </div>
            <MemoryCollectionControls enabled={enabled} onChanged={() => { void perform(load); }} />
            <MemoryIndexControls onUpdated={() => { void perform(load); }} />
          </div>
          <div className="memory-section-header">
            <div>
              <h3>
                已保存的记忆 <span>{memories.length}</span>
              </h3>
            </div>
            <button
              className="primary-button memory-add-button"
              disabled={!ready || loading || working}
              onClick={() => edit("new")}
            >
              <Plus size={16} />
              添加记忆
            </button>
          </div>
          <div className="memory-toolbar">
            <label className="memory-search">
              <Search size={17} />
              <input
                aria-label="搜索记忆"
                placeholder="搜索记忆"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
            </label>
            <Select aria-label="记忆范围" value={projectId} disabled={working || Boolean(editor) || Boolean(deleting)} onChange={setProjectId}
              className="memory-scope-select" options={[{value:"", label:"全局记忆"}, ...projectOptions]} />
          </div>
          {loading ? (
            <div className="settings-empty" role="status">
              <LoaderCircle className="spin" size={22} />
              正在加载记忆…
            </div>
          ) : !shown.length ? (
            <div className="settings-card settings-empty memory-empty">
              <Brain size={20} aria-hidden="true" />
              <h3>{query ? "没有找到相关记忆" : "还没有保存记忆"}</h3>
              <p>
                {query
                  ? "试试其他关键词。"
                  : "可以在这里添加，也可以在对话里说「请记住」。"}
              </p>
            </div>
          ) : (
            <ul className="settings-memory-list">
              {shown.map((memory) => (
                <li className="settings-card memory-card" key={memory.key}>
                  <div className="memory-item-heading">
                    <div className="memory-item-text">
                      {memory.manual_group && <h4>{memory.key}</h4>}
                      {memory.core_kind && <small className="memory-core-label">
                        {{ manual: "手动核心记忆", pinned: "已置顶", automatic: "自动核心记忆" }[memory.core_kind]}
                      </small>}
                      <p className="memory-item-content">{memory.content}</p>
                    </div>
                    <div className="memory-item-actions">
                      {memory.id && memory.state === "active" && memory.core_kind !== "manual" &&
                        memory.core_kind !== "pinned" &&
                        <Tooltip title="设为核心记忆">
                          <span className="tooltip-button-wrapper"><button
                            className="icon-button"
                            aria-label="设为核心记忆"
                            disabled={working}
                            onClick={() => setPinned(memory, true)}
                          ><Pin size={16} /></button></span>
                        </Tooltip>}
                      {memory.id && (memory.core_kind === "pinned" || memory.core_kind === "automatic") &&
                        <Tooltip title="移出核心记忆">
                          <span className="tooltip-button-wrapper"><button
                            className="icon-button"
                            aria-label="移出核心记忆"
                            disabled={working}
                            onClick={() => setPinned(memory, false)}
                          ><PinOff size={16} /></button></span>
                        </Tooltip>}
                      <Tooltip title="编辑记忆"><span className="tooltip-button-wrapper"><button
                        className="icon-button"
                        aria-label="编辑记忆"
                        disabled={working}
                        onClick={() => edit(memory)}
                      >
                        <PencilLine size={16} />
                      </button></span></Tooltip>
                      <Tooltip title="删除记忆"><span className="tooltip-button-wrapper"><button
                        className="icon-button memory-delete"
                        aria-label="删除记忆"
                        disabled={working}
                        onClick={() => {
                          setError("");
                          setDeleting(memory);
                        }}
                      >
                        <Trash2 size={16} />
                      </button></span></Tooltip>
                    </div>
                  </div>
                  <div className="memory-tags">
                    <span>{memoryCategories[memory.category ?? "preference"] ?? "长期事实"}</span>
                    <span>{memory.source_type === "automatic" ? "自动收集" : memory.source_type === "explicit" ? "明确保存" : memory.source_type === "migration" ? "旧数据迁移" : "手动维护"}</span>
                    {memory.state === "pending" && <span>待确认，编辑后保存即可使用</span>}
                  </div>
                  {!!memory.sources?.length && <details className="memory-sources"><summary><ChevronRight aria-hidden="true" size={16} />查看来源（{memory.sources.length}）</summary>
                    {memory.sources.map((source) => <div key={source.job_id}>
                      {source.original_text ? <p className="memory-item-content">原话：{source.original_text}</p> : <p>原话不可用。</p>}
                    </div>)}
                  </details>}
                  <time dateTime={memory.updated_at}>
                    更新于{" "}
                    {new Date(memory.updated_at).toLocaleString("zh-CN", {
                      hour12: false,
                    })}
                  </time>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
      {editor && (
        <Modal
          title={editor === "new" ? "添加记忆" : "编辑记忆"}
          onClose={() => {
            if (!working) setEditor(null);
          }}
        >
          <form
            className="memory-editor"
            onSubmit={(event) => {
              event.preventDefault();
              if (!working) void save();
            }}
          >
            <label htmlFor="memory-key">名称</label>
            <input
              id="memory-key"
              data-autofocus
              value={key}
              disabled={working || editor !== "new"}
              onChange={(event) => setKey(event.target.value)}
              maxLength={100}
              placeholder="例如：代码语言偏好"
              required
            />
            <label>记忆分类
              <Select aria-label="记忆分类" virtual={false} value={category} disabled={working} onChange={setCategory}
                options={Object.entries(memoryCategories).map(([value, label]) => ({ value, label }))} />
            </label>
            <label onKeyDownCapture={(event) => {
              if (event.key === "Escape" && projectPickerOpen) {
                event.preventDefault();
                event.stopPropagation();
                setProjectPickerOpen(false);
              }
            }}>关联项目
              <Select aria-label="关联项目" mode="multiple" allowClear value={selectedProjects} disabled={working}
                onChange={setSelectedProjects} options={projectOptions} placeholder="不选时保存为全局记忆"
                showSearch={{ optionFilterProp: "label" }}
                open={projectPickerOpen} onOpenChange={setProjectPickerOpen}
                getPopupContainer={(trigger) => trigger.closest("dialog") ?? document.body} />
            </label>
            <p>{selectedProjects.length ? "只在所选项目中使用这条记忆。" : "全局记忆可用于所有对话。"}</p>
            <label htmlFor="memory-content">要记住的内容</label>
            <textarea
              id="memory-content"
              value={content}
              disabled={working}
              onChange={(event) => setContent(event.target.value)}
              maxLength={2000}
              placeholder="例如：代码示例优先使用 Python"
              rows={5}
              required
            />
            {formError && (
              <p role="alert" className="error-text">
                {formError}
              </p>
            )}
            <div className="modal-actions">
              <button
                className="secondary-button"
                type="button"
                disabled={working}
                onClick={() => setEditor(null)}
              >
                取消
              </button>
              <button
                className="primary-button"
                disabled={working || !key.trim() || !content.trim()}
              >
                {working ? "保存中…" : "保存记忆"}
              </button>
            </div>
          </form>
        </Modal>
      )}
      {deleting && (
        <Modal
          title="删除记忆"
          onClose={() => {
            if (!working) setDeleting(null);
          }}
        >
          <div className="memory-editor">
            <p>
              确定删除这条记忆？原来的对话会保留。
            </p>
            {error && (
              <p role="alert" className="error-text">
                {error}
              </p>
            )}
            <div className="modal-actions">
              <button
                className="secondary-button"
                disabled={working}
                onClick={() => setDeleting(null)}
              >
                取消
              </button>
              <button
                className="primary-button danger-button"
                disabled={working}
                onClick={() =>
                  void perform(async () => {
                    await api(
                      memoryPath(deleting.key),
                      { method: "DELETE" },
                    );
                    setMemories((items) =>
                      items.filter((memory) => memory.key !== deleting.key),
                    );
                    setDeleting(null);
                    setNotice("记忆已删除。");
                  })
                }
              >
                {working ? "删除中…" : "确认删除"}
              </button>
            </div>
          </div>
        </Modal>
      )}
    </section>
  );
}
