import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useLocation, useMatch, useNavigate } from "react-router";
import {
  ArrowUpRight,
  Check,
  Clock3,
  Code2,
  Download,
  ImagePlus,
  LoaderCircle,
  MoreHorizontal,
  PanelLeft,
  PencilLine,
  RotateCcw,
  Search,
  Terminal,
  TriangleAlert,
  WifiOff,
  X,
} from "lucide-react";
import { api } from "./api";
import type { Message, RunTiming, Thread } from "./api";
import GlobalSearch from "./components/GlobalSearch";
import ProjectWorkspace from "./components/ProjectWorkspace";
import CompactRecord from "./components/CompactRecord";
import ContextPanel from "./components/ContextPanel";
import ContextControl from "./components/ContextControl";
import SettingsPage from "./components/SettingsPage";
import LibraryPage from "./components/LibraryPage";
import { librarySources, LibraryCitationDialog, type LibrarySource } from "./components/LibrarySources";
import { Composer } from "./components/Composer";
import MessageView, { ReplyMessages } from "./components/MessageView";
import MessageTimeline from "./components/MessageTimeline";
import TaskProgress from "./components/TaskProgress";
import Modal from "./components/Modal";
import WriteApproval from "./components/WriteApproval";
import Sidebar from "./components/Sidebar";
import ModelPicker, { thinkingLabel } from "./components/ModelPicker";
import { useChat } from "./useChat";
import { useConversationScroll } from "./useConversationScroll";
import { resolveSlashCommand, useSlashCommands } from "./slashCommands";

function ReplyElapsed({ run }: { run?: RunTiming }) {
  const [now, setNow] = useState(Date.now);
  const active = run?.status === "running" || run?.status === "stopping";
  useEffect(() => {
    if (!active) return;
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [active, run?.id]);
  const duration = !run ? null : active ? now - Date.parse(run.started_at)
    : run.elapsed_ms ?? (run.finished_at ? Date.parse(run.finished_at) - Date.parse(run.started_at) : null);
  const elapsed = duration === null || !Number.isFinite(duration) ? "—"
    : `${Math.max(active ? 0 : 1, Math.floor(duration / 1000))} 秒`;
  return <div className="reply-elapsed"><Clock3 size={15} aria-hidden="true" />用时 {elapsed}</div>;
}

export default function App() {
  const chat = useChat();
  const selectedModel = chat.catalog?.providers
    .find((provider) => provider.id === chat.selection?.provider)
    ?.models.find((model) => model.id === chat.selection?.model);
  const location = useLocation();
  const navigate = useNavigate();
  const settingsOpen = useMatch("/settings/*") !== null;
  const libraryOpen = useMatch("/libraries/*") !== null;
  const panelOpen = settingsOpen || libraryOpen;
  const scroll = useConversationScroll(chat.selected, chat.messages, !panelOpen);
  const olderAnchor = useRef<{ thread: string; messages: Message[]; element: Element | null; top: number } | null>(null);
  const navigationTarget = useRef<{ thread: string; id: string } | null>(null);
  const pendingLatest = useRef(false);
  const input = useRef<HTMLTextAreaElement>(null);
  const [mobile, setMobile] = useState(
    () => matchMedia("(max-width: 640px)").matches,
  );
  const [drawer, setDrawer] = useState(false);
  const [collapsed, setCollapsed] = useState(() => {
    try {
      return localStorage.getItem("liteharness.sidebar") === "collapsed";
    } catch {
      return false;
    }
  });
  const [searchOpen, setSearchOpen] = useState(false);
  const [online, setOnline] = useState(navigator.onLine);
  const [image, setImage] = useState<string | null>(null);
  const [librarySource, setLibrarySource] = useState<LibrarySource | null>(null);
  const [notice, setNotice] = useState("");
  const [modelPickerOpen, setModelPickerOpen] = useState(false);
  const [contextOpen, setContextOpen] = useState(false);
  const [compactingThread, setCompactingThread] = useState<string | null>(null);
  const compacting = useRef(false);
  const selectedThread = useRef(chat.selected);
  selectedThread.current = chat.selected;
  const [commandHelp, setCommandHelp] = useState(false);
  const [unknownCommand, setUnknownCommand] = useState<string | null>(null);
  const commandRequest = useRef<AbortController | null>(null);
  const commands = useSlashCommands(chat.connected, chat.draft.text.startsWith("/") || commandHelp);
  const commandScope = JSON.stringify([chat.selected, chat.activeProjectId, chat.selection, chat.draft.text]);
  const currentCommandScope = useRef(commandScope);
  currentCommandScope.current = commandScope;
  useEffect(() => {
    setContextOpen(false); setUnknownCommand(null); setCommandHelp(false);
  }, [chat.selected, chat.activeProjectId, chat.selection?.provider, chat.selection?.model, chat.selection?.thinking]);
  useEffect(() => () => { commandRequest.current?.abort(); commandRequest.current = null; }, [commandScope]);
  const [renameTarget, setRenameTarget] = useState<Thread | null>(null);
  const [revision, setRevision] = useState<{ threadId: string; message: Message; text: string } | null>(null);
  const [revising, setRevising] = useState(false);
  const [revisionError, setRevisionError] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<Thread | null>(null);
  const [deletingThread, setDeletingThread] = useState(false);
  const [title, setTitle] = useState("");
  const [saving, setSaving] = useState(false);
  const [renameError, setRenameError] = useState("");
  const menu = useRef<HTMLDetailsElement>(null);
  const renameOpener = useRef<HTMLElement | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const messageCount = chat.messages.filter(
    (message) => message.role === "user",
  ).length;

  useEffect(() => { navigationTarget.current = null; pendingLatest.current = false; }, [chat.selected]);

  useLayoutEffect(() => {
    const target = navigationTarget.current;
    if (target && target.thread === chat.selected) {
      const element = Array.from(scroll.body.current?.querySelectorAll<HTMLElement>("[data-user-message-id]") ?? [])
        .find((node) => node.dataset.userMessageId === target.id);
      const viewport = scroll.viewport.current;
      if (element && viewport) {
        const header = document.querySelector(".topbar")?.getBoundingClientRect();
        viewport.scrollTop += element.getBoundingClientRect().top - viewport.getBoundingClientRect().top - (header?.height ?? 52) - 12;
        navigationTarget.current = null;
      }
    }
    if (pendingLatest.current && !chat.hasNewer) { pendingLatest.current = false; scroll.resume(); }
  }, [chat.messages, chat.selected, chat.hasNewer]);

  useLayoutEffect(() => {
    const anchor = olderAnchor.current;
    if (!anchor) return;
    if (anchor.thread !== chat.selected || panelOpen) {
      olderAnchor.current = null;
      return;
    }
    if (anchor.messages !== chat.messages && anchor.element?.isConnected && scroll.viewport.current) {
      scroll.viewport.current.scrollTop += anchor.element.getBoundingClientRect().top - anchor.top;
      olderAnchor.current = null;
    }
  }, [chat.selected, chat.messages, panelOpen]);

  useEffect(() => {
    const viewport = scroll.viewport.current;
    if (!viewport || panelOpen) return;
    const onScroll = () => {
      if (viewport.scrollTop > 32 || !chat.selected || !chat.hasOlder || chat.olderLoading || chat.historyLoading || chat.busy || olderAnchor.current || navigationTarget.current) return;
      const element = scroll.body.current?.querySelector(".messages > :first-child") ?? null;
      const anchor = { thread: chat.selected, messages: chat.messages, element, top: element?.getBoundingClientRect().top ?? 0 };
      olderAnchor.current = anchor;
      scroll.pause();
      void chat.loadOlder().finally(() => {
        requestAnimationFrame(() => { if (olderAnchor.current === anchor) olderAnchor.current = null; });
      });
    };
    viewport.addEventListener("scroll", onScroll, { passive: true });
    return () => viewport.removeEventListener("scroll", onScroll);
  }, [chat.selected, chat.messages, chat.hasOlder, chat.olderLoading, chat.historyLoading, chat.busy, panelOpen]);

  useEffect(() => {
    const viewport = scroll.viewport.current;
    if (!viewport || panelOpen) return;
    const onScroll = () => {
      if (!chat.hasNewer || chat.newerLoading || chat.busy || navigationTarget.current || viewport.scrollHeight - viewport.scrollTop - viewport.clientHeight > 160) return;
      scroll.pause();
      void chat.loadNewer();
    };
    viewport.addEventListener("scroll", onScroll, { passive: true });
    return () => viewport.removeEventListener("scroll", onScroll);
  }, [chat.selected, chat.hasNewer, chat.newerLoading, chat.busy, panelOpen]);

  async function navigateToMessage(id: string) {
    if (!chat.selected) return;
    if (chat.busy) { setNotice("对话进行中，请完成后查看历史消息。"); return; }
    scroll.pause();
    chat.cancelWindowNavigation();
    olderAnchor.current = null;
    const target = { thread: chat.selected, id };
    navigationTarget.current = target;
    const existing = Array.from(scroll.body.current?.querySelectorAll<HTMLElement>("[data-user-message-id]") ?? []).find((node) => node.dataset.userMessageId === id);
    if (existing && scroll.viewport.current) {
      const header = document.querySelector(".topbar")?.getBoundingClientRect();
      scroll.viewport.current.scrollTop += existing.getBoundingClientRect().top - scroll.viewport.current.getBoundingClientRect().top - (header?.height ?? 52) - 12;
      navigationTarget.current = null;
    } else if (!await chat.loadWindow(id) && navigationTarget.current === target) navigationTarget.current = null;
  }

  useEffect(() => { setDrawer(false); setContextOpen(false); }, [location.pathname]);
  function openSettings() { scroll.pause(); setDrawer(false); void navigate("/settings"); }
  function openLibrary() { scroll.pause(); setDrawer(false); void navigate("/libraries"); }
  function backToChat() {
    let thread = chat.selected;
    if (chat.loading && !thread) {
      try { thread = localStorage.getItem("liteharness.thread"); } catch { /* 使用当前页面状态。 */ }
    }
    void navigate(thread ? `/chat/${encodeURIComponent(thread)}` : "/chat/new");
  }
  useLayoutEffect(() => {
    if (panelOpen) { scroll.pause(); scroll.viewport.current?.scrollTo({ top: 0 }); }
  }, [panelOpen]);

  useEffect(() => {
    const media = matchMedia("(max-width: 640px)");
    const update = () => {
      setMobile(media.matches);
      if (!media.matches) setDrawer(false);
    };
    media.addEventListener("change", update);
    const on = () => setOnline(true);
    const off = () => setOnline(false);
    window.addEventListener("online", on);
    window.addEventListener("offline", off);
    return () => {
      media.removeEventListener("change", update);
      window.removeEventListener("online", on);
      window.removeEventListener("offline", off);
    };
  }, []);
  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => setNotice(""), 2600);
    return () => clearTimeout(timer);
  }, [notice]);
  useEffect(() => {
    if (!menuOpen) return;
    const close = (event: PointerEvent) => {
      if (!menu.current?.contains(event.target as Node))
        menu.current?.removeAttribute("open");
    };
    document.addEventListener("pointerdown", close);
    return () => document.removeEventListener("pointerdown", close);
  }, [menuOpen]);

  function newChat() {
    void chat.selectProject("default");
    setDrawer(false);
    scroll.resume();
    if (!mobile) requestAnimationFrame(() => input.current?.focus());
  }

  async function sendMessage(expandedText?: string) {
    if (compacting.current) return;
    if (chat.hasNewer) {
      try { await chat.loadLatest(); }
      catch (error) { chat.setError(error instanceof Error ? error.message : "加载最新消息失败。"); return; }
    }
    if (compacting.current || currentCommandScope.current !== commandScope) return;
    scroll.resume();
    await chat.send(expandedText);
  }

  async function compactConversation(threadId: string, choice: NonNullable<typeof chat.selection>) {
    compacting.current = true;
    setCompactingThread(threadId);
    setContextOpen(false);
    scroll.resume();
    try {
      if (chat.hasNewer) await chat.loadLatest();
      const result = await api<{ record: Message }>(`/api/threads/${threadId}/summary/compact`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(choice),
      });
      chat.appendCompact(threadId, result.record);
    } catch (error) {
      const message = error instanceof Error ? error.message : "压缩失败，请重试。";
      if (selectedThread.current === threadId) chat.setError(message);
      else setNotice(message);
    } finally {
      if (selectedThread.current === threadId) void chat.refreshContext().catch(() => undefined);
      compacting.current = false;
      setCompactingThread(null);
    }
  }

  async function submitComposer(commandText?: string) {
    const text = (commandText ?? chat.draft.text).trim();
    if (chat.busy || compacting.current || commandRequest.current) return;
    if (!/^\/[a-zA-Z][a-zA-Z0-9-]*(?:[ \t]|$)/.test(text)) {
      await sendMessage();
      return;
    }
    const controller = new AbortController();
    commandRequest.current = controller;
    try {
      const resolved = await resolveSlashCommand(text, controller.signal);
      if (controller.signal.aborted || currentCommandScope.current !== commandScope) return;
      if (resolved.kind === "text" || resolved.kind === "prompt") {
        await sendMessage(resolved.text);
        return;
      }
      if (resolved.kind === "unknown") { setUnknownCommand(resolved.name); return; }
      if (chat.draft.files.length) { chat.setError("运行内置命令前请移除待发送的图片。"); return; }
      if (resolved.name === "compact" && (!chat.selected || !chat.selection)) {
        chat.setError("请先在当前对话完成至少两轮聊天，再生成摘要。");
        return;
      }
      chat.setError("");
      chat.updateDraft({ text: "" });
      if (resolved.name === "help") setCommandHelp(true);
      if (resolved.name === "new") {
        await chat.selectProject(chat.activeProjectId);
        scroll.resume();
      }
      if (resolved.name === "context") setContextOpen(true);
      if (resolved.name === "compact" && chat.selected && chat.selection) {
        await compactConversation(chat.selected, chat.selection);
      }
    } catch (error) {
      if (!controller.signal.aborted) chat.setError(error instanceof Error ? error.message : "命令执行失败。");
    } finally {
      if (commandRequest.current === controller) commandRequest.current = null;
    }
  }
  function select(id: string) {
    void chat.selectThread(id);
    setDrawer(false);
    if (!mobile) requestAnimationFrame(() => input.current?.focus());
  }
  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        if (document.querySelector("dialog[open]") && !drawer && !searchOpen) return;
        setDrawer(false); setSearchOpen(true);
        return;
      }
      if (document.querySelector("dialog[open]")) return;
      if (
        (event.ctrlKey || event.metaKey) &&
        event.shiftKey &&
        event.key.toLowerCase() === "o"
      ) {
        event.preventDefault();
        newChat();
      }
      if (event.key === "Escape") menu.current?.removeAttribute("open");
    }
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, [mobile, drawer, searchOpen]);

  function openRename(thread: Thread) {
    const opener = document.activeElement as HTMLElement | null;
    renameOpener.current =
      opener?.closest("details")?.querySelector("summary") ?? opener;
    menu.current?.removeAttribute("open");
    setRenameTarget(thread);
    setTitle(thread.title);
    setRenameError("");
  }
  async function saveTitle() {
    if (!renameTarget || !title.trim() || saving) return;
    setSaving(true);
    try {
      await chat.rename(renameTarget.id, title.trim());
      setRenameTarget(null);
      setNotice("会话名称已更新");
    } catch (failure) {
      setRenameError(
        failure instanceof Error ? failure.message : "重命名失败，请重试。",
      );
    } finally {
      setSaving(false);
    }
  }
  async function exportChat() {
    menu.current?.removeAttribute("open");
    if (!chat.selected) return;
    let messages: Message[];
    try { messages = (await api<{ messages: Message[] }>(`/api/threads/${chat.selected}/export`)).messages; }
    catch (failure) { chat.setError(failure instanceof Error ? failure.message : "导出失败。"); return; }
    const text =
      `# ${chat.current?.title ?? "LiteHarness 对话"}\n\n` +
      `项目：${chat.projects.find((p) => p.id === chat.current?.project_id)?.name ?? "默认项目"}\n\n` +
      messages
        .map(
          (message) =>
            `## ${message.role === "user" ? "用户" : message.role === "tool" ? `工具 ${message.name}` : message.role === "compact" ? "compact 已经压缩" : "LiteHarness"}\n\n${message.content}${message.images.map((src, index) => `\n\n![图片 ${index + 1}](${new URL(src, window.location.origin).href})`).join("")}`,
        )
        .join("\n\n---\n\n");
    const url = URL.createObjectURL(
      new Blob([text], { type: "text/markdown;charset=utf-8" }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = `${(chat.current?.title ?? "对话").replace(/[<>:"/\\|?*]/g, "_").slice(0, 60)}.md`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    setNotice("对话已导出为 Markdown");
  }
  const sidebarProps = {
    projects: chat.projects,
    onProject: (value: string) => { void chat.selectProject(value); setDrawer(false); scroll.resume(); requestAnimationFrame(() => input.current?.focus()); },
    onSaveProject: chat.saveProject,
    threads: chat.threads,
    selected: panelOpen ? null : chat.selected,
    unread: chat.unread,
    loading: chat.loading,
    connected: chat.connected,
    onSearch: () => { setDrawer(false); setSearchOpen(true); },
    onCollapse: () => setDrawer(false),
    onSelect: select,
    onNew: newChat,
    onRename: openRename,
    onPin: (thread: Thread) => { void chat.setThreadPinned(thread).catch((failure) => chat.setError(failure instanceof Error ? failure.message : "更新置顶状态失败。")); },
    onDelete: (thread: Thread) => setDeleteTarget(thread),
    onSettings: openSettings,
    settingsActive: settingsOpen,
    onLibraries: () => openLibrary(),
    librariesActive: libraryOpen,
  };
  const working = chat.stopping
    ? "正在停止当前任务…"
    : chat.messages.some(
          (message) => message.role === "tool" && message.status === "running",
        )
      ? "正在执行工具…"
      : "正在处理…";
  const pinnedRun = !chat.hasNewer
    ? [...chat.messages].reverse().find((message) => message.role === "user" && message.run?.plan?.length)?.run
    : undefined;
  const messageList = useMemo(() => {
  const turns: { user?: Message; compact?: Message; replies: Message[] }[] = [];
  for (const message of chat.messages) {
    if (message.role === "compact") turns.push({ compact: message, replies: [] });
    else if (message.role === "user") turns.push({ user: message, replies: [] });
    else {
      if (!turns.length) turns.push({ replies: [] });
      turns[turns.length - 1].replies.push(message);
    }
  }
    return (
                <div className="messages">
                  {turns.map(({ user, compact, replies: turnReplies }, index) => {
                    if (compact) return <CompactRecord key={compact.id} message={compact} />;
                    const replies = turnReplies.filter(
                      (message) =>
                        message.role === "tool" ||
                        message.content ||
                        message.thinking ||
                        message.images.length,
                    );
                    const sources = librarySources(replies);
                    const runStatus = user?.run?.status;
                    const active = runStatus === "running" || runStatus === "stopping";
                    return (
                      <div
                        className="conversation-turn"
                        key={user?.id ?? `initial-${index}`}
                        data-user-message-id={user?.id}
                      >
                        {user && (
                          <MessageView
                            message={user}
                            onImage={setImage}
                            onNotice={setNotice}
                            onEdit={chat.selected && chat.connected && !chat.busy && !compactingThread ? () => {
                              setRevisionError("");
                              setRevision({ threadId: chat.selected!, message: user, text: user.content });
                            } : undefined}
                          />
                        )}
                        {(replies.length > 0 || active) && (
                          <section
                            className="assistant-turn"
                            aria-label="AI 回复"
                          >
                            <ReplyMessages
                              messages={replies}
                              active={active}
                              run={user?.run}
                              onImage={setImage}
                              onNotice={setNotice}
                              sources={sources}
                              onSource={setLibrarySource}
                            />
                            <ReplyElapsed run={user?.run} />
                          </section>
                        )}
                      </div>
                    );
                  })}
                  {chat.busy &&
                    !chat.messages.some(
                      (message) => message.status === "streaming",
                    ) && (
                      <div className="working" role="status">
                        <LoaderCircle size={14} className="spin" />
                        {working}
                      </div>
                    )}
                  {compactingThread !== null && compactingThread === chat.selected && (
                    <div className="compact-record" role="status">
                      <span className="compact-record-button compact-progress">
                        <LoaderCircle size={14} className="spin" aria-hidden="true" />
                        正在压缩上下文…
                      </span>
                    </div>
                  )}
                </div>
    );
  }, [chat.messages, chat.busy, chat.connected, chat.selected, compactingThread, working]);
  return (
    <div className="page-scroll" ref={scroll.viewport}>
    <div
      className={`app-shell ${collapsed && !mobile ? "sidebar-collapsed" : ""}`}
    >
      <div className="desktop-sidebar">
        <div className="brand app-brand">
          <span className="brand-mark">L</span>
          <span>LiteHarness</span>
        </div>
        <Sidebar {...sidebarProps} inert={collapsed && !mobile} />
        <Tooltip title={collapsed ? "展开侧栏" : "收起侧栏"}><button
          className="icon-button sidebar-toggle"
          aria-expanded={!collapsed}
          aria-label={collapsed ? "展开侧栏" : "收起侧栏"}
          onClick={() => setCollapsed((previous) => {
            try { localStorage.setItem("liteharness.sidebar", previous ? "expanded" : "collapsed"); } catch {}
            return !previous;
          })}
        >
          <PanelLeft size={18} />
        </button></Tooltip>
        <Tooltip title="搜索对话 · Ctrl+K"><button className="icon-button sidebar-search-toggle" aria-label="全局搜索" onClick={() => setSearchOpen(true)} disabled={collapsed && !mobile}><Search size={18}/></button></Tooltip>
      </div>
      <main className="main-panel">
        <header className="topbar">
          <div className="topbar-title">
            <Tooltip title={mobile ? "打开会话列表" : "切换侧栏"}><button
              className="icon-button panel-toggle mobile-panel-toggle"
              aria-label={
                mobile ? "打开会话列表" : collapsed ? "展开侧栏" : "收起侧栏"
              }
              onClick={() => {
                if (mobile) setDrawer(true);
                else
                  setCollapsed((previous) => {
                    try {
                      localStorage.setItem(
                        "liteharness.sidebar",
                        previous ? "expanded" : "collapsed",
                      );
                    } catch {}
                    return !previous;
                  });
              }}
            >
              <PanelLeft size={18} />
            </button></Tooltip>
            <span className="current-title">
              {settingsOpen ? "设置" : libraryOpen ? "资料库" : chat.current?.title ?? "新对话"}
            </span>
          </div>
          <div className="topbar-right">
            <span
              className={`connection-state ${!online || !chat.connected ? "offline" : ""}`}
            >
              {!online || !chat.connected ? (
                <WifiOff size={13} />
              ) : chat.busy ? (
                <LoaderCircle size={13} className="spin" />
              ) : (
                <span className="local-dot" />
              )}
              <span>
                {!online
                  ? "离线"
                  : !chat.connected
                    ? "未连接"
                    : chat.busy
                      ? chat.stopping
                        ? "正在停止"
                        : "执行中"
                      : "就绪"}
              </span>
            </span>
            <span className="topbar-menu-slot">
            {chat.current && !panelOpen && (
              <details
                className="chat-menu"
                ref={menu}
                onToggle={(event) => setMenuOpen(event.currentTarget.open)}
              >
                <Tooltip title="会话操作"><summary
                  className="icon-button"
                  role="button"
                  aria-expanded={menuOpen}
                  aria-label="会话操作"
                >
                  <MoreHorizontal size={19} />
                </summary></Tooltip>
                <div className="menu-panel">
                  <button onClick={() => openRename(chat.current!)}>
                    <PencilLine size={15} />
                    重命名会话
                  </button>
                  <button
                    disabled={!chat.messages.length || chat.busy}
                    onClick={() => void exportChat()}
                  >
                    <Download size={15} />
                    导出 Markdown
                  </button>
                </div>
              </details>
            )}
            </span>
          </div>
        </header>
        <div style={{ display: panelOpen ? "none" : "contents" }}>
        {!panelOpen && <MessageTimeline key={chat.selected} items={chat.historyIndex} messages={chat.messages} viewport={scroll.viewport} disabled={chat.busy} onSelect={(id) => void navigateToMessage(id)} />}
        <div className="conversation-shell">
          <div
            className="conversation"
            onClickCapture={(event) => {
              const summary = (event.target as HTMLElement).closest("summary");
              if (
                summary &&
                !(summary.parentElement as HTMLDetailsElement)?.open
              )
                scroll.pause();
            }}
            role="log"
            aria-label="对话消息"
            aria-live="off"
          >
            <div ref={scroll.body} className="conversation-content">
              {(chat.error || !online) && (
                <div className="error-banner" role="alert">
                  <TriangleAlert size={16} />
                  <span>
                    {!online
                      ? "网络连接已断开，草稿会保留在当前浏览器。"
                      : chat.error}
                  </span>
                  {!chat.connected && (
                    <button
                      className="retry-connection"
                      onClick={() => void chat.reconnect()}
                      disabled={chat.loading}
                    >
                      <RotateCcw size={13} />
                      重试连接
                    </button>
                  )}
                  <button
                    className="icon-button"
                    aria-label="关闭提示"
                    onClick={() => chat.setError("")}
                  >
                    <X size={15} />
                  </button>
                </div>
              )}
              {chat.loading || chat.historyLoading ? (
                <div className="history-loading" role="status">
                  <LoaderCircle size={20} className="spin" />
                  <span>正在加载对话…</span>
                  <div className="skeleton-line" />
                  <div className="skeleton-line short" />
                </div>
              ) : !chat.messages.length ? (
                <div className="welcome">
                  <div className="welcome-mark">
                    <Terminal size={26} strokeWidth={1.5} />
                  </div>
                  <h1>有什么需要处理的？</h1>
                  <p>一起梳理问题，或把想法变成可以运行的代码。</p>
                  <div className="suggestions">
                    <button
                      disabled={compactingThread !== null}
                      onClick={() => {
                        chat.updateDraft({
                          text: "查看工作目录，介绍当前项目的结构。",
                        });
                        input.current?.focus();
                      }}
                    >
                      <Code2 size={20} />
                      <span>
                        了解项目结构<small>阅读文件，梳理代码</small>
                      </span>
                      <ArrowUpRight size={16} />
                    </button>
                    <button
                      disabled={compactingThread !== null}
                      onClick={() =>
                        document
                          .querySelector<HTMLInputElement>(
                            ".composer input[type=file]",
                          )
                          ?.click()
                      }
                    >
                      <ImagePlus size={20} />
                      <span>
                        分析一张图片<small>截图、报错或文档</small>
                      </span>
                      <ArrowUpRight size={16} />
                    </button>
                  </div>
                </div>
              ) : (
                messageList
              )}
            </div>
          </div>
        </div>
        <Composer
          taskProgress={pinnedRun && <TaskProgress key={pinnedRun.id} run={pinnedRun} />}
          conversationId={chat.selected}
          permissionMode={chat.permissionMode}
          fullAccessAllowed={chat.fullAccessAllowed}
          onPermissionChange={(mode) => {
            void chat.setPermissionMode(mode).catch((failure) => chat.setError(failure.message));
          }}
          permissionChangeDisabled={chat.permissionChangeDisabled}
          projectControl={<ProjectWorkspace projects={chat.projects} projectId={chat.activeProjectId} locked={chat.projectLocked} disabled={!chat.connected || chat.loading || chat.historyLoading} onChange={(id) => void chat.chooseConversationProject(id)} />}
          contextControl={
            <ContextControl usage={chat.contextUsage} open={contextOpen} onOpenChange={setContextOpen} disabled={!chat.connected || compactingThread !== null}>
              <ContextPanel threadId={chat.selected} choice={chat.selection} usage={chat.contextUsage} busy={chat.busy} onCompacted={chat.appendCompact} onUpdated={chat.refreshContext} />
            </ContextControl>
          }
          ref={input}
          scrollViewport={scroll.viewport}
          scrollBody={scroll.body}
          hasMessages={chat.messages.length > 0}
          hasNewer={chat.hasNewer}
          onJump={() => {
            if (!chat.hasNewer) { scroll.resume(); return; }
            pendingLatest.current = true;
            void chat.loadLatest().catch((error) => { pendingLatest.current = false; chat.setError(error instanceof Error ? error.message : "加载最新消息失败。"); });
          }}
          draft={chat.draft}
          commands={commands}
          model={selectedModel?.name || chat.model}
          thinking={
            chat.selection && selectedModel && selectedModel.thinking.length > 1
              ? thinkingLabel(chat.selection.thinking, selectedModel, false)
              : undefined
          }
          onSelectModel={() => setModelPickerOpen(true)}
          modelSelectionReady={Boolean(chat.catalog && chat.selection && compactingThread === null)}
          onAddImages={chat.addImages}
          busy={chat.busy}
          stopping={chat.stopping}
          canStop={chat.canStop}
          disabled={chat.loading || chat.historyLoading || compactingThread !== null}
          online={chat.connected && online}
          onChange={chat.updateDraft}
          onSend={() => void submitComposer()}
          onExecuteCommand={(text) => void submitComposer(text)}
          onStop={() => void chat.stop()}
          onImage={setImage}
          onError={chat.setError}
        />
        {chat.writeApprovalsAllowed && chat.approvalRunId && <WriteApproval
          key={chat.approvalRunId}
          runId={chat.approvalRunId}
          onFullAccess={chat.fullAccessAllowed && chat.permissionMode === "workspace"
            ? () => chat.setPermissionMode("full_access") : undefined}
        />}
        {commandHelp && <Modal title="斜杠命令" onClose={() => setCommandHelp(false)}>
          <dl className="slash-help">{commands.map((command) => <div key={command.name}>
            <dt>{command.usage}</dt><dd>{command.description}</dd>
          </div>)}</dl>
        </Modal>}
        {unknownCommand && <Modal title={`未知命令 /${unknownCommand}`} onClose={() => setUnknownCommand(null)}>
          <p>输入 /help 可查看可用命令。</p>
          <button type="button" className="primary-button" onClick={() => {
            setUnknownCommand(null); void sendMessage();
          }}>按原文发送</button>
        </Modal>}
        <div className="sr-only" role="status" aria-live="polite">
          {chat.busy
            ? working
            : messageCount
              ? "本轮处理已结束"
              : "可以输入消息"}
        </div>
        </div>
      {settingsOpen && <SettingsPage projects={chat.projects} onBack={backToChat} onUpdated={() => void chat.refreshContext().catch(() => undefined)} />}
      {libraryOpen && <LibraryPage projects={chat.projects} />}
      </main>
      {librarySource && <LibraryCitationDialog key={librarySource.id} source={librarySource} onClose={() => setLibrarySource(null)} />}
      {notice && (
        <div className="toast" role="status">
          <Check size={15} />
          {notice}
        </div>
      )}
      {modelPickerOpen && chat.catalog && chat.selection && (
        <ModelPicker
          catalog={chat.catalog}
          selection={chat.selection}
          busy={chat.busy}
          onApply={chat.selectModel}
          onClose={() => setModelPickerOpen(false)}
        />
      )}
      {image && (
        <Modal title="图片预览" image onClose={() => setImage(null)}>
          <img src={image} alt="图片原图" />
          <a className="download-image" href={image} download="图片">
            <Download size={15} />
            保存图片
          </a>
        </Modal>
      )}
      {deleteTarget && <Modal title="删除会话" onClose={() => { if (!deletingThread) setDeleteTarget(null); }}>
        <p>确定删除会话「{deleteTarget.title}」？此操作无法撤销。</p>
        <div className="modal-actions">
          <button type="button" className="secondary-button" disabled={deletingThread} onClick={() => setDeleteTarget(null)}>取消</button>
          <button type="button" className="primary-button" disabled={deletingThread} onClick={async () => {
            setDeletingThread(true);
            try {
              await chat.deleteThread(deleteTarget.id);
              setDeleteTarget(null);
              setNotice("会话已删除");
            } catch (failure) {
              setDeleteTarget(null);
              setNotice(failure instanceof Error ? failure.message : "删除失败，请重试。");
            } finally {
              setDeletingThread(false);
            }
          }}>{deletingThread ? "删除中…" : "确认删除"}</button>
        </div>
      </Modal>}
      {revision && revision.threadId === chat.selected && <Modal title="修改提问" onClose={() => { if (!revising) setRevision(null); }}>
        <form className="rename-form" onSubmit={async (event) => {
          event.preventDefault();
          setRevising(true);
          setRevisionError("");
          try {
            await chat.revise(revision.threadId, revision.message.id, revision.text);
            setRevision(null);
          } catch (failure) {
            setRevisionError(failure instanceof Error ? failure.message : "修改失败，请重试。");
          } finally {
            setRevising(false);
          }
        }}>
          <label htmlFor="revised-question">提问内容</label>
          <textarea id="revised-question" data-autofocus rows={5} value={revision.text} disabled={revising}
            onChange={(event) => setRevision({ ...revision, text: event.target.value })} />
          <p>修改后会从这里创建新对话，原对话会保留。{revision.message.images.length > 0 && "原有图片也会保留。"}</p>
          {revisionError && <p role="alert">{revisionError}</p>}
          <div className="modal-actions">
            <button type="button" className="secondary-button" disabled={revising} onClick={() => setRevision(null)}>取消</button>
            <button type="submit" className="primary-button" disabled={revising || chat.busy ||
              revision.text.trim() === revision.message.content.trim() || (!revision.text.trim() && !revision.message.images.length)}>
              {revising ? "发送中…" : "修改并发送"}
            </button>
          </div>
        </form>
      </Modal>}
      {renameTarget && (
        <Modal
          title="重命名会话"
          returnTo={renameOpener.current}
          onClose={() => setRenameTarget(null)}
        >
          <form
            className="rename-form"
            onSubmit={(event) => {
              event.preventDefault();
              void saveTitle();
            }}
          >
            <label htmlFor="thread-title">会话名称</label>
            <input
              id="thread-title"
              data-autofocus
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              maxLength={80}
              autoFocus
            />
            <span className="field-hint">{title.length} / 80</span>
            {renameError && <p role="alert">{renameError}</p>}
            <div className="modal-actions">
              <button
                type="button"
                className="secondary-button"
                onClick={() => setRenameTarget(null)}
              >
                取消
              </button>
              <button
                className="primary-button"
                disabled={!title.trim() || saving}
              >
                {saving ? <LoaderCircle size={15} className="spin" /> : null}
                保存名称
              </button>
            </div>
          </form>
        </Modal>
      )}
      {searchOpen && <GlobalSearch onClose={() => setSearchOpen(false)} onSelect={(id) => { setSearchOpen(false); select(id); }} />}
      {drawer && (
        <Modal
          title="会话列表"
          closeLabel="关闭侧栏"
          onClose={() => setDrawer(false)}
        >
          <Sidebar {...sidebarProps} />
        </Modal>
      )}
    </div>
    </div>
  );
}
import { Tooltip } from "antd";
