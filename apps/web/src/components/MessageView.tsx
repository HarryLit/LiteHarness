import { Children, Fragment, isValidElement, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import {
  Brain,
  Check,
  ChevronDown,
  CircleCheck,
  CircleX,
  Clock3,
  Copy,
  Image as ImageIcon,
  LoaderCircle,
  Pencil,
  Terminal,
  TriangleAlert,
} from "lucide-react";
import { Tooltip } from "antd";
import ReactMarkdown from "react-markdown";
import type { LibrarySource } from "./LibrarySources";
import remarkGfm from "remark-gfm";
import type { Message, RunTiming } from "../api";
import { api } from "../api";
import Modal from "./Modal";

function MessageImage({ src, onImage }: { src: string; onImage: (src: string) => void }) {
  const [displaySrc, setDisplaySrc] = useState(src);
  useEffect(() => {
    if (import.meta.env.MODE !== "desktop" || !src.startsWith("/api/")) {
      setDisplaySrc(src);
      return;
    }
    const abort = new AbortController();
    let objectUrl: string | undefined;
    setDisplaySrc("");
    void fetch(src, { signal: abort.signal }).then((response) => {
      if (!response.ok) throw new Error("图片加载失败");
      return response.blob();
    }).then((blob) => {
      if (!abort.signal.aborted) {
        objectUrl = URL.createObjectURL(blob);
        setDisplaySrc(objectUrl);
      }
    }).catch(() => undefined);
    return () => { abort.abort(); if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [src]);
  return <button type="button" className="image-thumbnail" aria-label="放大图片"
    disabled={!displaySrc} onClick={() => onImage(displaySrc)}>
    <img className="message-image" src={displaySrc || undefined} alt="上传的图片" />
    <span><ImageIcon size={13} />查看原图</span>
  </button>;
}

const toolDisplayNames = new Map([
  ["search_library", "检索资料库"],
  ["web_search", "联网搜索"],
  ["read_webpage", "阅读网页"],
  ["read_skill", "读取 Skill"],
  ["update_task_plan", "更新任务进度"],
  ["delegate_task", "委派子任务"],
  ["spawn_agent", "启动子 Agent"],
  ["fork_agent", "从历史启动子 Agent"],
  ["browser_open", "打开浏览器页面"],
  ["browser_observe", "观察浏览器页面"],
  ["browser_click", "点击网页元素"],
  ["browser_fill", "填写网页输入"],
  ["browser_scroll", "滚动网页"],
  ["desktop_observe", "观察桌面窗口"],
  ["desktop_click", "点击窗口"],
  ["desktop_hotkey", "按下快捷键"],
  ["desktop_scroll", "滚动窗口"],
  ["desktop_type_text", "输入文字"],
  ["save_memory", "保存记忆"],
  ["propose_memory", "提交记忆候选"],
  ["queue_memory", "提交记忆候选"],
  ["search_memory", "查询记忆"],
  ["delete_memory", "删除记忆"],
  ["add_numbers", "计算加法"],
  ["get_current_time", "获取当前时间"],
  ["get_current_location", "根据 IP 估算位置"],
  ["get_approximate_location_by_ip", "根据 IP 估算位置"],
  ["list_directory", "列出目录"],
  ["read_file", "读取文件"],
  ["write_file", "写入文件"],
  ["replace_text", "替换文本"],
  ["search_text", "搜索文本"],
  ["run_command", "执行命令"],
  ["run_wsl_command", "执行 WSL 命令"],
]);

async function writeClipboard(text: string) {
  try {
    await navigator.clipboard.writeText(text);
    return;
  } catch {
    // Older browsers and insecure origins may not expose the Clipboard API.
    const previous = document.activeElement as HTMLElement | null;
    const selection = window.getSelection();
    const ranges = selection ? Array.from({ length: selection.rangeCount }, (_, i) => selection.getRangeAt(i).cloneRange()) : [];
    const input = document.createElement("textarea");
    input.value = text;
    input.readOnly = true;
    input.style.cssText = "position:fixed;left:-9999px;top:0;opacity:0";
    document.body.append(input);
    try {
      input.select();
      if (!document.execCommand("copy")) throw new Error("Copy failed");
    } finally {
      input.remove();
      previous?.focus({ preventScroll: true });
      if (selection && ranges.length) {
        selection.removeAllRanges();
        ranges.forEach((range) => selection.addRange(range));
      }
    }
  }
}

function sentTime(value?: string) {
  if (!value) return null;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return null;
  const today = new Date();
  const time = date.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });
  return date.toDateString() === today.toDateString()
    ? time
    : `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")} ${time}`;
}

export function CopyButton({
  text,
  label,
  iconOnly = false,
  onNotice,
}: {
  text: string;
  label: string;
  iconOnly?: boolean;
  onNotice: (text: string) => void;
}) {
  const [copied, setCopied] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  async function copy() {
    try {
      await writeClipboard(text);
      setCopied(true);
      clearTimeout(timer.current);
      timer.current = setTimeout(() => setCopied(false), 1800);
    } catch {
      onNotice("复制失败，请选中文字后手动复制。");
    }
  }
  return (
    <Tooltip title={iconOnly ? "复制" : null}>
    <button
      type="button"
      className="icon-button copy-button"
      aria-label={copied ? "已复制" : label}
      onClick={() => void copy()}
    >
      {copied ? <Check size={14} /> : <Copy size={14} />}
      {!iconOnly && <span>{copied ? "已复制" : label}</span>}
    </button>
    </Tooltip>
  );
}

function CodeBlock({
  children,
  onNotice,
}: {
  children?: ReactNode;
  onNotice: (text: string) => void;
}) {
  const code = Children.toArray(children).find((child) =>
    isValidElement(child),
  );
  const props = isValidElement<{ className?: string; children?: ReactNode }>(
    code,
  )
    ? code.props
    : undefined;
  const text = String(props?.children ?? "").replace(/\n$/, "");
  const language = props?.className?.replace("language-", "") ?? "代码";
  return (
    <div className="code-block">
      <div className="code-header">
        <span>{language}</span>
        <CopyButton text={text} label="复制代码" onNotice={onNotice} />
      </div>
      <pre>{children}</pre>
    </div>
  );
}

export function MarkdownView({ content, onNotice, sources, onSource }: {
  content: string;
  onNotice: (text: string) => void;
  sources?: Map<string, LibrarySource>;
  onSource?: (source: LibrarySource) => void;
}) {
  return <ReactMarkdown
    remarkPlugins={[remarkGfm]}
    components={{
      pre: ({ children }) => <CodeBlock onNotice={onNotice}>{children}</CodeBlock>,
      table: ({ children }) => <div className="table-scroll"><table>{children}</table></div>,
      a: ({ children, href }) => {
        if (href?.startsWith("#source-")) {
          const source = sources?.get(href.slice("#source-".length));
          return source ? <button type="button" className="library-citation" onClick={() => onSource?.(source)}>{children}</button> : null;
        }
        return <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>;
      },
    }}
  >{content}</ReactMarkdown>;
}

function Thinking({ message }: { message: Message }) {
  const streaming = message.status === "streaming";
  const [open, setOpen] = useState(streaming && !message.content);
  const manual = useRef(false);
  useEffect(() => {
    if (!manual.current) setOpen(streaming && !message.content);
  }, [streaming, Boolean(message.content)]);
  return (
    <details className="thinking-disclosure" open={open}>
      <summary
        aria-expanded={open}
        onClick={(event) => {
          event.preventDefault();
          manual.current = true;
          setOpen((previous) => !previous);
        }}
      >
        <Brain size={15} />
        <span>{streaming && !message.content ? "正在思考" : "思考过程"}</span>
        <ChevronDown size={13} />
      </summary>
      <div className="thinking thinking-content" role="group" aria-label="思考内容" tabIndex={0}>
        {message.thinking}
      </div>
    </details>
  );
}

type HistoryState = "unopened" | "expanded" | "collapsed";

function HistoryContent({ state, children }: { state: HistoryState; children: ReactNode }) {
  return (
    <div className="tool-history-content" inert={state !== "expanded"}>
      <div>{state !== "unopened" && children}</div>
    </div>
  );
}

type MessageViewProps = {
  message: Message;
  thinkingHistory?: HistoryState;
  intermediate?: boolean;
  onImage: (src: string) => void;
  onNotice: (text: string) => void;
  onEdit?: () => void;
  sources?: Map<string, LibrarySource>;
  onSource?: (source: LibrarySource) => void;
};

export function ReplyMessages({ messages, active, run, ...viewProps }: Omit<MessageViewProps, "message" | "thinkingHistory" | "intermediate"> & {
  messages: Message[];
  active: boolean;
  run?: RunTiming;
}) {
  const [history, setHistory] = useState<HistoryState>("unopened");
  const showHistory = history === "expanded";
  let latestToolIndex = -1;
  let latestReplyIndex = -1;
  messages.forEach((message, index) => {
    if (message.role === "tool") latestToolIndex = index;
    if (message.role === "assistant" && (message.content || message.images.length)) latestReplyIndex = index;
  });
  const previewToolIndex = active ? latestToolIndex : -1;
  const finalReplyIndex = latestReplyIndex > latestToolIndex ? latestReplyIndex : -1;
  const hasHistory = messages.some((message, index) =>
    index !== previewToolIndex && (index !== finalReplyIndex || Boolean(message.thinking)),
  );
  const status = !run || run.status === "complete" ? "已完成"
    : run.status === "cancelled" ? "已停止"
    : run.status === "failed" ? "执行失败"
    : run.status === "interrupted" ? "已中断" : "进行中";
  const Icon = active ? Clock3 : run && run.status !== "complete" ? CircleX : CircleCheck;
  const statusLabel = <><Icon size={15} aria-hidden="true" /><span>{status}</span></>;

  return <>
    {hasHistory ? (
      <button
        type="button"
        className="reply-status tool-history-toggle"
        aria-label={`${status}，${showHistory ? "收起" : "展开"}执行过程`}
        aria-expanded={showHistory}
        onClick={() => setHistory((previous) => previous === "expanded" ? "collapsed" : "expanded")}
      >
        {statusLabel}
        <ChevronDown className="tool-history-chevron" size={15} aria-hidden="true" />
      </button>
    ) : <div className="reply-status">{statusLabel}</div>}
    {messages.map((message, index) => {
      const historyOnly = index !== finalReplyIndex && index !== previewToolIndex;
      const view = <MessageView
        message={message}
        intermediate={historyOnly && message.role === "assistant"}
        thinkingHistory={index === finalReplyIndex ? history : undefined}
        {...viewProps}
      />;
      return (
        <Fragment key={message.id}>
          {historyOnly ? <HistoryContent state={history}>{view}</HistoryContent> : view}
        </Fragment>
      );
    })}
  </>;
}

function ChildTranscript({ session, onClose, onNotice, onImage }: {
  session: string; onClose: () => void;
  onNotice: MessageViewProps["onNotice"]; onImage: MessageViewProps["onImage"];
}) {
  const [page, setPage] = useState<{ messages: Message[]; next_before?: number | null }>();
  const [error, setError] = useState("");
  const [request, setRequest] = useState<{ before?: number }>({});
  useEffect(() => {
    const controller = new AbortController();
    const query = request.before ? `?before=${request.before}` : "";
    void api<NonNullable<typeof page>>(`/api/threads/${encodeURIComponent(session)}/messages${query}`,
      { signal: controller.signal }).then((result) => setPage(result)).catch(() => {
        if (!controller.signal.aborted) setError("无法加载子会话记录。");
    });
    return () => controller.abort();
  }, [session, request]);
  return <Modal title="子会话记录" onClose={onClose}>
    <div className="compact-summary">
      {error && <p role="alert">{error}</p>}
      {!page && !error && <p role="status">正在加载…</p>}
      {page?.next_before && <button type="button" className="secondary-button"
        onClick={() => setRequest({ before: page.next_before ?? undefined })}>查看更早记录</button>}
      {page?.messages.map((message) => <MessageView key={message.id} message={message} onNotice={onNotice} onImage={onImage} />)}
      {request.before && <button type="button" className="secondary-button" onClick={() => setRequest({})}>回到最新</button>}
    </div>
  </Modal>;
}

export default function MessageView({
  message,
  thinkingHistory,
  intermediate = false,
  onImage,
  onNotice,
  onEdit,
  sources,
  onSource,
}: MessageViewProps) {
  const [childSession, setChildSession] = useState<string | null>(null);
  if (message.role === "tool") {
    const toolName = message.name ?? "工具";
    const displayName = toolDisplayNames.get(toolName) ?? toolName;
    let result: unknown = message.content;
    try {
      result = JSON.parse(message.content);
    } catch {
      /* 工具也可返回普通文字。 */
    }
    const outcome =
      result && typeof result === "object"
        ? (result as Record<string, unknown>)
        : null;
    const delegated = ["delegate_task", "spawn_agent", "fork_agent"].includes(toolName) && Array.isArray(outcome?.tasks)
      ? outcome.tasks as { task_id: string; task: string; status: string; answer?: string; error?: string; child_session_id?: string }[] : [];
    const unsettled = delegated.filter((task) => ["failed", "timeout", "cancelled"].includes(task.status)).length;
    const failed =
      message.status === "error" || (delegated.length > 0 && unsettled === delegated.length) ||
      outcome?.timed_out ||
      (typeof outcome?.returncode === "number" && outcome.returncode !== 0);
    const status =
      message.status === "running" ? "running" : failed ? "error" : "success";
    const text =
      typeof result === "object"
        ? JSON.stringify(result, null, 2)
        : message.content;
    return (
      <details className={`tool-card ${status}`}>
        <summary>
          <Terminal size={15} />
          <span>{displayName}</span>
          <span className={`tool-status ${status}`}>
            {status === "running" ? (
              <>
                <LoaderCircle size={13} className="spin" /> {delegated.length ? `${delegated.filter((task) => task.status === "complete").length}/${delegated.length} 已完成` : "执行中"}
              </>
            ) : failed ? (
              <>
                <TriangleAlert size={13} />
                {outcome?.timed_out
                  ? "已超时"
                  : typeof outcome?.returncode === "number"
                    ? `退出码 ${outcome.returncode}`
                    : "执行失败"}
              </>
            ) : (
              <>
                <Check size={13} /> {unsettled ? `${unsettled} 项未完成` : "已完成"}
              </>
            )}
          </span>
          <ChevronDown size={13} />
        </summary>
        <div
          className="tool-detail"
          role="group"
          aria-label={`${displayName}详情`}
          tabIndex={0}
        >
          <div className="detail-label">
            参数
            <CopyButton
              text={JSON.stringify(message.args ?? {}, null, 2)}
              label="复制参数"
              onNotice={onNotice}
            />
          </div>
          <pre>{JSON.stringify(message.args, null, 2)}</pre>
          <div className="detail-label">
            执行结果
            {message.content && (
              <CopyButton text={text} label="复制结果" onNotice={onNotice} />
            )}
          </div>
          {delegated.length ? <ul className="delegated-results">
            {delegated.map((task) => <li key={task.task_id}>
              <strong>{task.task}</strong>
              <span>{({ pending: "等待中", running: "执行中", complete: "已完成", failed: "执行失败", timeout: "已超时", cancelled: "已取消" } as Record<string, string>)[task.status]}</span>
              {task.answer && <MarkdownView content={task.answer} onNotice={onNotice} sources={sources} onSource={onSource} />}
              {task.error && <p>{task.error}</p>}
              {task.child_session_id && <button type="button" className="secondary-button"
                onClick={() => setChildSession(task.child_session_id ?? null)}>查看子会话</button>}
            </li>)}
          </ul> : <pre>{text || "等待执行结果…"}</pre>}
          {childSession && <ChildTranscript session={childSession} onClose={() => setChildSession(null)} onNotice={onNotice} onImage={onImage} />}
        </div>
      </details>
    );
  }
  const thinking = message.thinking ? <Thinking message={message} /> : null;
  if (!message.content && !thinking && !message.images.length)
    return null;
  return (
    <article className={`message ${message.role}`}>
      <div className="message-body">
        {message.images.map((src, index) => <MessageImage key={index} src={src} onImage={onImage} />)}
        {thinking && (thinkingHistory ? <HistoryContent state={thinkingHistory}>{thinking}</HistoryContent> : thinking)}
        {message.content && (
          <div className={intermediate ? "markdown execution-message" : "markdown"}>
            <MarkdownView content={message.content} onNotice={onNotice} sources={sources} onSource={onSource} />
          </div>
        )}
        {["cancelled", "failed", "interrupted"].includes(message.status) && (
          <div className="message-state">
            <TriangleAlert size={13} />
            {message.status === "cancelled" ? "用户停止" : "执行中断"}
          </div>
        )}
      </div>
      {message.role === "user" && message.status !== "streaming" && (
        <div className="message-actions">
          {sentTime(message.run?.started_at) && (
            <time className="message-sent-time" dateTime={message.run!.started_at}>
              {sentTime(message.run?.started_at)}
            </time>
          )}
          {message.content && (
            <CopyButton
              text={message.content}
              label="复制"
              iconOnly
              onNotice={onNotice}
            />
          )}
          {onEdit && <Tooltip title="修改提问">
            <button type="button" className="icon-button" aria-label="修改提问" onClick={onEdit}>
              <Pencil size={14} />
            </button>
          </Tooltip>}
        </div>
      )}
    </article>
  );
}
