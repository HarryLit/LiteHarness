import { useEffect, useRef, useState } from "react";
import { matchPath, useLocation, useNavigate } from "react-router";
import { api, consumeEvents, imageData, supportsThinking } from "./api";
import { createClientId } from "./clientId";
import type {
  Message,
  RunEvent,
  Thread,
  ModelChoice,
  ModelCatalog,
  ContextUsage,
  Project,
  PermissionMode,
} from "./api";

export type Draft = { text: string; files: File[] };
export type { PermissionMode } from "./api";
export const MAX_IMAGES = 10;
type Running = { id: string | null; stopping: boolean };
export type HistoryIndexItem = { id: string; preview: string; image_count: number; reply_preview?: string; created_at?: string | null };
const emptyDraft: Draft = { text: "", files: [] };
function threadFromPath(pathname: string) {
  const match = matchPath("/chat/:threadId", pathname);
  if (!match) return undefined;
  return match.params.threadId === "new" ? null : match.params.threadId ?? null;
}
export const isActive = (thread?: Thread) =>
  ["running", "stopping"].includes(thread?.status ?? "");

function readDrafts(): Record<string, Draft> {
  try {
    const saved = JSON.parse(
      localStorage.getItem("liteharness.drafts") ?? "{}",
    );
    const drafts: Record<string, Draft> = {};
    for (const [id, text] of Object.entries(saved)) {
      if (typeof text === "string") drafts[id] = { text, files: [] };
    }
    return drafts;
  } catch {
    return {};
  }
}

export function useChat() {
  const location = useLocation();
  const navigate = useNavigate();
  const locationRef = useRef(location);
  locationRef.current = location;
  function writeThreadUrl(id: string | null, replace = false) {
    const pathname = id ? `/chat/${encodeURIComponent(id)}` : "/chat/new";
    if (locationRef.current.pathname === pathname) return;
    void navigate(pathname, { replace });
  }
  const [defaultFolders, setDefaultFolders] = useState<string[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectFilter, setProjectFilter] = useState(() => {
    try { const saved = localStorage.getItem("liteharness.project") ?? "all"; return saved === "none" ? "default" : saved; } catch { return "all"; }
  });
  const projectRef = useRef(projectFilter);
  const newDraftKey = () => projectRef.current === "all" || projectRef.current === "default" ? "new" : `new:${projectRef.current}`;
  const [threads, setThreads] = useState<Thread[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const selectedRef = useRef<string | null>(null);
  const [cache, setCache] = useState<Record<string, Message[]>>({});
  const [cursors, setCursors] = useState<Record<string, number | null>>({});
  const [olderLoading, setOlderLoading] = useState(false);
  const [newerCursors, setNewerCursors] = useState<Record<string, number | null>>({});
  const [historyIndex, setHistoryIndex] = useState<HistoryIndexItem[]>([]);
  const [newerLoading, setNewerLoading] = useState(false);
  const windowRequest = useRef(0);
  const [contextUsage, setContextUsage] = useState<ContextUsage | null>(null);
  const contextRequest = useRef(0);
  const [drafts, setDrafts] = useState(readDrafts);
  const draftsRef = useRef(drafts);
  const [runs, setRuns] = useState<Record<string, Running>>({});
  const requests = useRef(new Map<string, AbortController>());
  const versions = useRef<Record<string, number>>({});
  const metadataVersion = useRef(0);
  const creating = useRef(false);
  const [preparing, setPreparing] = useState(false);
  const [unread, setUnread] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [model, setModel] = useState("");
  const [catalog, setCatalog] = useState<ModelCatalog | null>(null);
  const [choices, setChoices] = useState<Record<string, ModelChoice>>(() => {
    try {
      return JSON.parse(localStorage.getItem("liteharness.models") ?? "{}");
    } catch {
      return {};
    }
  });
  const choicesRef = useRef(choices);

  function validChoice(key: string): ModelChoice | null {
    if (!catalog) return null;
    const saved = choicesRef.current?.[key];
    const provider = catalog.providers.find(
      (item) => item.id === saved?.provider,
    );
    const option = provider?.models.find((item) => item.id === saved?.model);
    if (!option || !saved) return catalog.default;
    const thinking = saved.thinking === "auto" ? option.thinking_default : option.thinking_legacy?.[saved.thinking] ?? saved.thinking;
    return { ...saved, thinking: supportsThinking(option, thinking) ? thinking : option.thinking_default };
  }
  function saveChoice(key: string, choice: ModelChoice) {
    const next = { ...choicesRef.current, [key]: choice };
    choicesRef.current = next;
    setChoices(next);
    try {
      localStorage.setItem("liteharness.models", JSON.stringify(next));
    } catch {}
  }
  const [loading, setLoading] = useState(true);
  const [historyLoading, setHistoryLoading] = useState<string | null>(null);
  const [connected, setConnected] = useState(false);
  const [fullAccessAllowed, setFullAccessAllowed] = useState(false);
  const [writeApprovalsAllowed, setWriteApprovalsAllowed] = useState(false);
  const [permissionModes, setPermissionModes] = useState<Record<string, PermissionMode>>({});
  const [changingPermission, setChangingPermission] = useState(false);

  function patchDraft(key: string, patch: Partial<Draft>) {
    const next = {
      ...draftsRef.current,
      [key]: { ...(draftsRef.current[key] ?? emptyDraft), ...patch },
    };
    draftsRef.current = next;
    setDrafts(next);
    try {
      localStorage.setItem(
        "liteharness.drafts",
        JSON.stringify(
          Object.fromEntries(
            Object.entries(next)
              .filter(([, draft]) => draft.text)
              .map(([id, draft]) => [id, draft.text]),
          ),
        ),
      );
    } catch {
      /* 隐私模式下继续使用内存草稿。 */
    }
  }

  async function refreshThreads() {
    const version = metadataVersion.current;
    const items = await api<Thread[]>("/api/threads");
    if (metadataVersion.current === version) setThreads(items);
    return items;
  }

  async function loadHistory(id: string, { follow = false } = {}) {
    const version = versions.current[id] ?? 0;
    const metadata = metadataVersion.current;
    const result = await api<{ thread: Thread; messages: Message[]; next_before: number | null }>(
      `/api/threads/${id}/messages`,
    );
    if (!requests.current.has(id) && (versions.current[id] ?? 0) === version) {
      setCache((previous) => ({ ...previous, [id]: result.messages }));
      setCursors((previous) => ({ ...previous, [id]: result.next_before }));
      setNewerCursors((previous) => ({ ...previous, [id]: null }));
    }
    if (metadataVersion.current === metadata) {
      setThreads((previous) =>
        previous.map((thread) => (thread.id === id ? result.thread : thread)),
      );
    }
    if (follow && selectedRef.current === id) void followActiveRun(result.thread);
  }

  async function loadWindow(messageId: string) {
    const id = selectedRef.current;
    if (!id || requests.current.has(id) || isActive(threads.find((thread) => thread.id === id))) return false;
    const request = ++windowRequest.current;
    versions.current[id] = (versions.current[id] ?? 0) + 1;
    const version = versions.current[id];
    try {
      const page = await api<{ messages: Message[]; next_before: number | null; next_after: number | null }>(
        `/api/threads/${encodeURIComponent(id)}/message-window?${new URLSearchParams({ around: messageId })}`);
      if (selectedRef.current !== id || request !== windowRequest.current || versions.current[id] !== version || requests.current.has(id)) return false;
      setCache((previous) => ({ ...previous, [id]: page.messages }));
      setCursors((previous) => ({ ...previous, [id]: page.next_before }));
      setNewerCursors((previous) => ({ ...previous, [id]: page.next_after }));
      return true;
    } catch (failure) {
      if (selectedRef.current === id) setError(failure instanceof Error ? failure.message : "定位消息失败。");
      return false;
    }
  }

  function cancelWindowNavigation() {
    ++windowRequest.current;
    const id = selectedRef.current;
    if (id) versions.current[id] = (versions.current[id] ?? 0) + 1;
  }

  async function loadNewer() {
    const id = selectedRef.current;
    const after = id ? newerCursors[id] : null;
    if (!id || !after || newerLoading || requests.current.has(id)) return;
    const version = versions.current[id] ?? 0;
    setNewerLoading(true);
    try {
      const page = await api<{ messages: Message[]; next_after: number | null }>(`/api/threads/${encodeURIComponent(id)}/message-window?after=${after}`);
      if (selectedRef.current !== id || (versions.current[id] ?? 0) !== version) return;
      setCache((previous) => {
        const current = previous[id] ?? [];
        const ids = new Set(current.map((item) => item.id));
        return { ...previous, [id]: [...current, ...page.messages.filter((item) => !ids.has(item.id))] };
      });
      setNewerCursors((previous) => ({ ...previous, [id]: page.next_after }));
    } catch (failure) {
      if (selectedRef.current === id) setError(failure instanceof Error ? failure.message : "加载历史失败。");
    } finally { setNewerLoading(false); }
  }

  async function loadLatest() {
    const id = selectedRef.current;
    if (!id) return;
    ++windowRequest.current;
    versions.current[id] = (versions.current[id] ?? 0) + 1;
    await loadHistory(id);
  }

  async function loadOlder() {
    const id = selectedRef.current;
    if (!id || !cursors[id] || olderLoading) return;
    const before = cursors[id];
    const version = versions.current[id] ?? 0;
    setOlderLoading(true);
    try {
      const result = await api<{ messages: Message[]; next_before: number | null }>(`/api/threads/${id}/messages?before=${before}`);
      if ((versions.current[id] ?? 0) !== version) return;
      setCache((previous) => {
        const current = previous[id] ?? [];
        const ids = new Set(current.map((item) => item.id));
        return { ...previous, [id]: [...result.messages.filter((item) => !ids.has(item.id)), ...current] };
      });
      setCursors((previous) => ({ ...previous, [id]: result.next_before }));
    } catch (error) {
      setError(error instanceof Error ? error.message : "加载历史失败。");
    } finally { setOlderLoading(false); }
  }

  async function selectThread(id: string | null, navigation: "push" | "replace" | "none" = "push") {
    ++windowRequest.current;
    if (selectedRef.current !== id) setHistoryIndex([]);
    contextRequest.current += 1;
    const target = threads.find((t) => t.id === id);
    if (target && projectRef.current !== "all" && projectRef.current !== (target.project_id ?? "default")) {
      projectRef.current = target.project_id ?? "default"; setProjectFilter(projectRef.current);
      try { localStorage.setItem("liteharness.project", projectRef.current); } catch {}
    }
    selectedRef.current = id;
    setSelected(id);
    if (navigation !== "none") writeThreadUrl(id, navigation === "replace");
    setError("");
    setUnread((previous) => previous.filter((item) => item !== id));
    try {
      if (id) localStorage.setItem("liteharness.thread", id);
      else localStorage.removeItem("liteharness.thread");
    } catch {
      /* 会话仍可在当前页面切换。 */
    }
    if (!id) { setHistoryLoading(null); return; }
    setHistoryLoading(id);
    try {
      await loadHistory(id, { follow: true });
    } catch (failure) {
      if (selectedRef.current === id)
        setError(failure instanceof Error ? failure.message : "加载会话失败。");
    } finally {
      setHistoryLoading((current) => (current === id ? null : current));
    }
  }

  async function reconnect() {
    setLoading(true);
    setError("");
    try {
      const [items, health, models, projectItems, workspace] = await Promise.all([
        refreshThreads(),
        api<{ model: string; full_access_allowed?: boolean; write_approvals_allowed?: boolean }>("/api/health"),
        api<ModelCatalog>("/api/models"),
        api<Project[]>("/api/projects"),
        api<{folders: string[]}>("/api/workspace"),
      ]);
      setProjects(projectItems);
      setDefaultFolders(workspace.folders);
      if (!["all", "default"].includes(projectRef.current) && !projectItems.some((p) => p.id === projectRef.current)) {
        projectRef.current = "all"; setProjectFilter("all");
      }
      setModel(health.model);
      setFullAccessAllowed(health.full_access_allowed === true);
      setWriteApprovalsAllowed((health.write_approvals_allowed ?? health.full_access_allowed) === true);
      setCatalog(models);
      setConnected(true);
      const currentPath = locationRef.current.pathname;
      let saved = threadFromPath(currentPath);
      if (saved === undefined) {
        saved = selectedRef.current;
        try { saved ??= localStorage.getItem("liteharness.thread"); } catch { /* 使用页面内选中的会话。 */ }
      }
      if (saved && items.some((thread) => thread.id === saved)) {
        const restored = items.find((thread) => thread.id === saved)!;
        if (projectRef.current !== "all" && projectRef.current !== (restored.project_id ?? "default")) {
          projectRef.current = restored.project_id ?? "default"; setProjectFilter(projectRef.current);
          try { localStorage.setItem("liteharness.project", projectRef.current); } catch {}
        }
        await selectThread(saved, currentPath === "/" ? "replace" : "none");
      } else {
        await selectThread(null, saved || currentPath === "/" ? "replace" : "none");
        if (saved) setError("该对话不存在或已被删除。");
      }
    } catch {
      setConnected(false);
      setError("无法连接后端，请确认 API 服务已启动，然后重试连接。");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void reconnect();
    return () => {
      for (const controller of requests.current.values()) controller.abort();
    };
  }, []);

  useEffect(() => {
    if (!connected || loading) return;
    const restoreFromUrl = () => {
      const id = threadFromPath(location.pathname);
      if (id === undefined) return;
      if (id && !threads.some((thread) => thread.id === id)) {
        void selectThread(null, "replace");
        setError("该对话不存在或已被删除。");
      } else if (id !== selectedRef.current) {
        void selectThread(id, "none");
      }
    };
    restoreFromUrl();
  }, [connected, loading, threads, location.pathname]);

  useEffect(() => {
    if (!threads.some(isActive)) return;
    const interval = window.setInterval(() => {
      void refreshThreads().catch(() => undefined);
      const id = selectedRef.current;
      if (id && !requests.current.has(id))
        void loadHistory(id, { follow: true }).catch(() => undefined);
    }, 1500);
    return () => clearInterval(interval);
  }, [threads.some(isActive)]);

  async function followActiveRun(thread: Thread) {
    const id = thread.id;
    const runId = thread.active_run_id;
    if (!runId || requests.current.has(id)) return;
    const controller = new AbortController();
    requests.current.set(id, controller);
    try {
      const response = await fetch(
        `/api/threads/${encodeURIComponent(id)}/runs/${encodeURIComponent(runId)}/events`,
        { signal: controller.signal },
      );
      if (response.status !== 404) await consumeEvents(response, (event) => receive(event, id));
    } catch {
      // When the connection returns, the active-run poll attaches again.
    } finally {
      requests.current.delete(id);
      setRuns((previous) => {
        const next = { ...previous };
        delete next[id];
        return next;
      });
      if (!controller.signal.aborted) await loadHistory(id).catch(() => undefined);
    }
  }

  function receive(event: RunEvent, id: string, optimisticId?: string) {
    if (event.permission_mode) {
      const mode = event.permission_mode;
      setPermissionModes((previous) => ({ ...previous, [id]: mode }));
    }
    if (event.type === "message" && selectedRef.current === id) void refreshContext().catch(() => undefined);
    if (event.type === "snapshot" && event.messages) {
      const incoming = event.messages;
      const replaced = new Set([...incoming.map((message) => message.id), ...(event.replaced_ids ?? []), optimisticId]);
      const run = event.run;
      setCache((previous) => ({
        ...previous,
        [id]: [...(previous[id] ?? []).filter((message) =>
          !replaced.has(message.id) && !message.id.startsWith(`stream-${event.run_id}-`),
        ), ...incoming.map((message) => message.role === "user" && run ? { ...message, run } : message)],
      }));
      if (event.run_id) setRuns((previous) => ({
        ...previous,
        [id]: { id: event.run_id!, stopping: previous[id]?.stopping ?? run?.status === "stopping" },
      }));
      return;
    }
    if (event.type === "start" && typeof event.message === "object") {
      const user = event.message;
      setCache((previous) => {
        const messages = previous[id] ?? [];
        if (messages.some((message) => message.id === user.id)) return previous;
        const index = messages.findIndex((message) => message.id === optimisticId);
        return { ...previous, [id]: index < 0 ? [...messages, user] :
          messages.map((message, position) => position === index ? user : message) };
      });
    }
    if (event.run) {
      const run = event.run;
      setCache((previous) => {
        const messages = previous[id] ?? [];
        let index = messages.length - 1;
        while (index >= 0 && messages[index].role !== "user") index--;
        if (index < 0) return previous;
        return { ...previous, [id]: messages.map((message, position) =>
          position === index ? { ...message, run } : message,
        ) };
      });
    }
    if (event.type === "start") {
      setRuns((previous) => ({
        ...previous,
        [id]: { id: event.run_id!, stopping: previous[id]?.stopping ?? false },
      }));
      void refreshThreads().catch(() => undefined);
    } else if (event.type === "notice") {
      if (event.status !== "cancelled" && selectedRef.current === id)
        setError(String(event.message));
    } else if (event.type === "delta") {
      if (!event.text && !event.thinking) return;
      setCache((previous) => {
        const messages = previous[id] ?? [];
        const existing = messages.find(
          (message) => message.id === event.message_id,
        );
        const updated: Message = {
          id: event.message_id!,
          role: "assistant",
          images: [],
          status: "streaming",
          content: (existing?.content ?? "") + (event.text ?? ""),
          thinking: (existing?.thinking ?? "") + (event.thinking ?? ""),
        };
        return {
          ...previous,
          [id]: existing
            ? messages.map((message) =>
                message.id === updated.id ? updated : message,
              )
            : [...messages, updated],
        };
      });
    } else if (event.type === "tool_progress" && event.message_id) {
      setCache((previous) => ({ ...previous, [id]: (previous[id] ?? []).map((message) =>
        message.id === event.message_id && message.status === "running"
          ? { ...message, content: event.text ?? "" } : message) }));
    } else if (
      ["message", "tool_start", "tool_end"].includes(event.type) &&
      typeof event.message === "object"
    ) {
      const message = event.message;
      setCache((previous) => {
        const messages = previous[id] ?? [];
        const index = messages.findIndex(
          (item) => item.id === message.id || item.id === event.replace_id,
        );
        return {
          ...previous,
          [id]:
            index < 0
              ? [...messages, message]
              : messages.map((item, position) =>
                  position === index ? message : item,
                ),
        };
      });
    }
  }

  async function send(expandedText?: string) {
    const originalKey = selectedRef.current ?? newDraftKey();
    const permissionMode = fullAccessAllowed ? permissionModes[originalKey] ?? "workspace" : "workspace";
    const newProject = projectRef.current === "all" ? "default" : projectRef.current;
    const payload = draftsRef.current[originalKey] ?? emptyDraft;
    const choice = validChoice(originalKey);
    const text = (expandedText ?? payload.text).trim();
    let id = selectedRef.current;
    if (
      (!text && !payload.files.length) ||
      !connected ||
      creating.current ||
      (id &&
        (requests.current.has(id) ||
          isActive(threads.find((thread) => thread.id === id))))
    )
      return;
    const provider = catalog?.providers.find(
      (item) => item.id === choice?.provider,
    );
    const option = provider?.models.find((item) => item.id === choice?.model);
    if (provider && !provider.available) {
      setError(`请先在后端配置 ${provider.key_env}，再选择该提供商。`);
      return;
    }
    if (
      option?.vision === false &&
      (payload.files.length ||
        (id && cache[id]?.some((item) => item.images.length)))
    ) {
      setError("该模型不支持图片，请选择支持图片的模型，或新建文字对话。");
      return;
    }
    creating.current = !id;
    setPreparing(!id);
    const controller = new AbortController();
    let accepted = false;
    if (id) requests.current.set(id, controller);
    patchDraft(originalKey, emptyDraft);
    setError("");
    try {
      if (!id) {
        const thread = await api<Thread>("/api/threads", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ project_id: newProject }) });
        id = thread.id;
        setPermissionModes((previous) => {
          const next = { ...previous, [thread.id]: permissionMode };
          delete next[originalKey];
          return next;
        });
        if (choice) saveChoice(id, validChoice(originalKey) ?? choice);
        requests.current.set(id, controller);
        setThreads((previous) => [thread, ...previous]);
        if (selectedRef.current === null && newDraftKey() === originalKey) {
          selectedRef.current = id;
          setSelected(id);
          writeThreadUrl(id);
          try {
            localStorage.setItem("liteharness.thread", id);
          } catch {}
        }
      }
      creating.current = false;
      setPreparing(false);
      versions.current[id] = (versions.current[id] ?? 0) + 1;
      setRuns((previous) => ({
        ...previous,
        [id!]: { id: null, stopping: false },
      }));
      const images = await Promise.all(payload.files.map(imageData));
      const user: Message = {
        id: createClientId(),
        role: "user",
        content: text,
        thinking: "",
        images,
        status: "complete",
      };
      setCache((previous) => ({
        ...previous,
        [id!]: [...(previous[id!] ?? []), user],
      }));
      const form = new FormData();
      form.set("thread_id", id);
      form.set("message", text);
      form.set("permission_mode", permissionMode);
      if (choice) {
        form.set("model_provider", choice.provider);
        form.set("model_name", choice.model);
        form.set("model_thinking", choice.thinking);
      }
      for (const file of payload.files) form.append("images", file);
      const response = await fetch("/api/chat", {
        method: "POST",
        body: form,
        signal: controller.signal,
      });
      accepted = response.ok;
      await consumeEvents(response, (event) => receive(event, id!, user.id));
      if (selectedRef.current !== id)
        setUnread((previous) => [...new Set([...previous, id!])]);
    } catch (failure) {
      if (failure instanceof TypeError) setConnected(false);
      if (!accepted) {
        const key = id ?? originalKey;
        const current = draftsRef.current[key] ?? emptyDraft;
        patchDraft(key, {
          text:
            current.text && current.text !== payload.text
              ? `${payload.text}\n\n${current.text}`
              : payload.text,
          files: [...payload.files, ...current.files],
        });
      }
      if (selectedRef.current === id || id === null)
        setError(
          (failure instanceof Error ? failure.message : "发送失败。") +
            (!accepted ? " 内容已恢复到草稿。" : " 请检查当前任务状态后继续。"),
        );
    } finally {
      creating.current = false;
      setPreparing(false);
      if (id) {
        requests.current.delete(id);
        setRuns((previous) => {
          const next = { ...previous };
          delete next[id!];
          return next;
        });
        await loadHistory(id, { follow: true }).catch(() => undefined);
      }
      await refreshThreads().catch(() => undefined);
    }
  }

  async function revise(threadId: string, messageId: string, text: string) {
    const choice = validChoice(threadId);
    const permissionMode = fullAccessAllowed ? permissionModes[threadId] ?? "workspace" : "workspace";
    const form = new FormData();
    form.set("thread_id", threadId);
    form.set("revise_message_id", messageId);
    form.set("message", text);
    form.set("permission_mode", permissionMode);
    if (choice) {
      form.set("model_provider", choice.provider);
      form.set("model_name", choice.model);
      form.set("model_thinking", choice.thinking);
    }
    const { thread_id: revisionId } = await api<{ thread_id: string }>("/api/chat", { method: "POST", body: form });
    if (choice) saveChoice(revisionId, choice);
    setPermissionModes((previous) => ({ ...previous, [revisionId]: permissionMode }));
    await refreshThreads().catch(() => undefined);
    if (selectedRef.current === threadId) await selectThread(revisionId);
  }

  async function stop() {
    const id = selectedRef.current;
    if (!id) return;
    const runId =
      runs[id]?.id ?? threads.find((thread) => thread.id === id)?.active_run_id;
    if (!runId) return;
    setRuns((previous) => ({
      ...previous,
      [id]: { id: runId, stopping: true },
    }));
    try {
      await api(`/api/runs/${runId}/cancel`, { method: "POST" });
      await refreshThreads();
    } catch {
      setRuns((previous) => ({
        ...previous,
        [id]: { id: runId, stopping: false },
      }));
      setError("停止请求未成功，请重试。");
    } finally {
      if (!requests.current.has(id))
        setRuns((previous) => {
          const next = { ...previous };
          delete next[id];
          return next;
        });
    }
  }

  async function rename(id: string, title: string) {
    const result = await api<Thread>(`/api/threads/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title }),
    });
    metadataVersion.current += 1;
    setThreads((previous) =>
      previous.map((thread) => (thread.id === id ? result : thread)),
    );
  }

  async function deleteThread(id: string) {
    await api(`/api/threads/${id}`, { method: "DELETE" });
    metadataVersion.current += 1;
    versions.current[id] = (versions.current[id] ?? 0) + 1;
    setThreads((previous) => previous.filter((thread) => thread.id !== id));
    setUnread((previous) => previous.filter((item) => item !== id));
    setCache((previous) => { const next = { ...previous }; delete next[id]; return next; });
    setCursors((previous) => { const next = { ...previous }; delete next[id]; return next; });
    if (selectedRef.current === id) await selectThread(null);
  }

  const current = threads.find((thread) => thread.id === selected);
  const running = selected ? runs[selected] : undefined;
  const choice = validChoice(selected ?? newDraftKey());
  const busy = preparing || Boolean(running) || isActive(current);
  useEffect(() => {
    const id = selected;
    if (!id) { setHistoryIndex([]); return; }
    let cancelled = false;
    void api<{ items: HistoryIndexItem[] }>(`/api/threads/${encodeURIComponent(id)}/message-index`)
      .then((result) => { if (!cancelled && selectedRef.current === id) setHistoryIndex(result.items); })
      .catch(() => { if (!cancelled && selectedRef.current === id) setHistoryIndex([]); });
    return () => { cancelled = true; };
  }, [selected, busy]);
  function appendCompact(id: string, message: Message) {
    versions.current[id] = (versions.current[id] ?? 0) + 1;
    setCache((previous) => {
      const messages = previous[id] ?? [];
      return messages.some((item) => item.id === message.id) ? previous : { ...previous, [id]: [...messages, message] };
    });
  }
  async function refreshContext() {
    const version = ++contextRequest.current;
    const id = selectedRef.current;
    const selectedChoice = validChoice(id ?? newDraftKey());
    if (!selectedChoice) { setContextUsage(null); return; }
    const query = new URLSearchParams({ provider: selectedChoice.provider, model: selectedChoice.model });
    const activeProject = id ? threads.find((t) => t.id === id)?.project_id : projectRef.current === "all" ? "default" : projectRef.current;
    if (!id && activeProject) query.set("project_id", activeProject);
    const usage = await api<ContextUsage>(`${id ? `/api/threads/${id}/context` : "/api/context"}?${query}`);
    if (contextRequest.current === version && selectedRef.current === id && validChoice(id ?? newDraftKey())?.model === selectedChoice.model && validChoice(id ?? newDraftKey())?.provider === selectedChoice.provider) setContextUsage(usage);
  }
  useEffect(() => {
    void refreshContext().catch(() => undefined);
  }, [selected, choice?.provider, choice?.model, busy, catalog, projectFilter, current?.project_id, projects]);
  useEffect(() => { setContextUsage(null); }, [selected, choice?.provider, choice?.model, projectFilter, current?.project_id]);
  async function selectProject(value: string) {
    projectRef.current = value; setProjectFilter(value);
    try { localStorage.setItem("liteharness.project", value); } catch {}
    await selectThread(null);
  }
  async function saveProject(name: string, id?: string, folders?: string[]) {
    const result = await api<Project>(id ? `/api/projects/${id}` : "/api/projects", {
      method: id ? "PATCH" : "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, folders }),
    });
    setProjects((items) => id ? items.map((p) => p.id === id ? result : p) : [...items, result]);
    if (!id) await selectProject(result.id);
    return result;
  }
  async function chooseConversationProject(projectId: string | null) {
    const id = selectedRef.current;
    if (!id) { await selectProject(projectId ?? "default"); return; }
    if (threads.find((t) => t.id === id)?.project_locked || requests.current.has(id)) return;
    try {
      const result = await api<Thread>(`/api/threads/${id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ project_id: projectId }) });
      metadataVersion.current += 1;
      setThreads((items) => items.map((t) => t.id === id ? result : t));
      if (selectedRef.current === id) {
        contextRequest.current += 1;
        projectRef.current = projectId ?? "default"; setProjectFilter(projectRef.current);
        try { localStorage.setItem("liteharness.project", projectRef.current); } catch {}
      }
    } catch (failure) { setError(failure instanceof Error ? failure.message : "选择项目失败。"); }
  }
  async function setThreadPinned(thread: Thread) {
    const result = await api<Thread>(`/api/threads/${thread.id}/pin`, {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pinned: !thread.pinned }),
    });
    metadataVersion.current += 1;
    setThreads((items) => items.map((item) => item.id === result.id ? { ...item, pinned: result.pinned } : item));
  }
  const activeProjectId = current?.project_id ?? (projectFilter === "all" ? "default" : projectFilter);
  const approvalRunId = running?.id ?? current?.active_run_id;
  const permissionChangeDisabled = changingPermission || (busy && !approvalRunId);

  async function setPermissionMode(mode: PermissionMode) {
    if (permissionChangeDisabled) return;
    const key = selectedRef.current ?? newDraftKey();
    if (approvalRunId) {
      setChangingPermission(true);
      try {
        await api(`/api/runs/${encodeURIComponent(approvalRunId)}/permission`, {
          method: "PATCH", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ permission_mode: mode }),
        });
      } finally {
        setChangingPermission(false);
      }
    }
    setPermissionModes((previous) => ({ ...previous, [key]: mode }));
  }
  return {
    projects, projectFilter, selectProject, saveProject, chooseConversationProject,
    workspaceFolders: current?.workspace_folders ?? projects.find((p) => p.id === activeProjectId)?.effective_folders ?? defaultFolders,
    projectLocked: Boolean(current?.project_locked || running || preparing),
    activeProjectId,
    threads,
    selected,
    current,
    approvalRunId,
    model: validChoice(selected ?? newDraftKey())?.model ?? model,
    catalog,
    selection: validChoice(selected ?? newDraftKey()),
    selectModel: (choice: ModelChoice) =>
      saveChoice(selectedRef.current ?? newDraftKey(), choice),
    loading,
    connected,
    fullAccessAllowed,
    writeApprovalsAllowed,
    permissionMode: fullAccessAllowed ? permissionModes[selected ?? newDraftKey()] ?? "workspace" : "workspace",
    setPermissionMode,
    permissionChangeDisabled,
    error,
    setError,
    unread,
    messages: selected ? (cache[selected] ?? []) : [],
    hasOlder: Boolean(selected && cursors[selected]),
    hasNewer: Boolean(selected && newerCursors[selected]),
    historyIndex, loadWindow, loadNewer, newerLoading, loadLatest, cancelWindowNavigation,
    loadOlder, olderLoading, contextUsage, refreshContext, appendCompact,
    historyLoading:
      historyLoading === selected && selected !== null && !cache[selected],
    draft: drafts[selected ?? newDraftKey()] ?? emptyDraft,
    updateDraft: (patch: Partial<Draft>) =>
      patchDraft(selectedRef.current ?? newDraftKey(), patch),
    addImages: (files: File[]) => {
      const key = selectedRef.current ?? newDraftKey();
      patchDraft(key, {
        files: [...(draftsRef.current[key]?.files ?? []), ...files].slice(0, MAX_IMAGES),
      });
    },
    busy,
    stopping: running?.stopping || current?.status === "stopping",
    canStop: Boolean(running?.id || current?.active_run_id),
    selectThread,
    newThread: () => selectThread(null),
    send,
    revise,
    stop,
    rename,
    deleteThread,
    setThreadPinned,
    reconnect,
    retryHistory: () => selected && selectThread(selected),
  };
}
