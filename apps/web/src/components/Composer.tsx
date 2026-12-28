import { forwardRef, useEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { Select, Tooltip } from "antd";
import {
  ArrowDown,
  ArrowUp,
  TriangleAlert,
  ChevronDown,
  Cpu,
  ImagePlus,
  LoaderCircle,
  Shield,
  ShieldAlert,
  Square,
  X,
} from "lucide-react";
import { MAX_IMAGES, type Draft, type PermissionMode } from "../useChat";
import type { SlashCommand } from "../slashCommands";
const IMAGE_LIMIT_MESSAGE = "最多添加 10 张图片，请删除后再添加。";

function ScrollToLatest({ viewport, body, enabled, hasNewer, onJump }: {
  viewport: RefObject<HTMLDivElement | null>;
  body: RefObject<HTMLDivElement | null>;
  enabled: boolean;
  hasNewer: boolean;
  onJump: () => void;
}) {
  const [awayFromBottom, setAwayFromBottom] = useState(false);
  useEffect(() => {
    const element = viewport.current;
    if (!element) return;
    const update = () => setAwayFromBottom(element.scrollHeight - element.scrollTop - element.clientHeight > 65);
    element.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", update);
    const observer = new ResizeObserver(update);
    if (body.current) observer.observe(body.current);
    update();
    return () => {
      element.removeEventListener("scroll", update);
      window.removeEventListener("resize", update);
      observer.disconnect();
    };
  }, [viewport, body, enabled]);
  const visible = enabled && (awayFromBottom || hasNewer);
  return <button type="button" className={`scroll-bottom${visible ? " is-visible" : ""}`} aria-label="回到最新消息" aria-hidden={!visible} tabIndex={visible ? 0 : -1} disabled={!visible} onClick={onJump}>
    <ArrowDown size={16} />回到最新
  </button>;
}

export const Composer = forwardRef<
  HTMLTextAreaElement,
  {
    draft: Draft;
    conversationId: string | null;
    projectControl?: ReactNode;
    contextControl?: ReactNode;
    taskProgress?: ReactNode;
    permissionMode: PermissionMode;
    fullAccessAllowed: boolean;
    onPermissionChange: (mode: PermissionMode) => void;
    permissionChangeDisabled: boolean;
    model: string;
    thinking?: string;
    onSelectModel: () => void;
    modelSelectionReady: boolean;
    onAddImages: (files: File[]) => void;
    busy: boolean;
    stopping: boolean;
    canStop: boolean;
    disabled: boolean;
    online: boolean;
    onChange: (patch: Partial<Draft>) => void;
    onSend: () => void;
    onExecuteCommand: (text: string) => void;
    onStop: () => void;
    onImage: (src: string) => void;
    onError: (text: string) => void;
    scrollViewport: RefObject<HTMLDivElement | null>;
    scrollBody: RefObject<HTMLDivElement | null>;
    hasMessages: boolean;
    hasNewer: boolean;
    onJump: () => void;
    commands: SlashCommand[];
  }
>(function Composer(
  {
    draft,
    conversationId,
    projectControl,
    contextControl,
    taskProgress,
    permissionMode,
    fullAccessAllowed,
    onPermissionChange,
    permissionChangeDisabled,
    model,
    thinking,
    onSelectModel,
    modelSelectionReady,
    onAddImages,
    busy,
    stopping,
    canStop,
    disabled,
    online,
    onChange,
    onSend,
    onExecuteCommand,
    onStop,
    onImage,
    onError,
    scrollViewport,
    scrollBody,
    hasMessages,
    hasNewer,
    onJump,
    commands,
  },
  forwardedRef,
) {
  const textarea = useRef<HTMLTextAreaElement | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const dragDepth = useRef(0);
  const [dragging, setDragging] = useState(false);
  const [oversized, setOversized] = useState<File[]>([]);
  const [dismissed, setDismissed] = useState<string | null>(null);
  const [commandIndex, setCommandIndex] = useState(0);
  const [focused, setFocused] = useState(false);
  useEffect(() => { setCommandIndex(0); }, [commands]);
  const prefix = /^\/([a-zA-Z0-9-]*)$/.exec(draft.text)?.[1];
  const matches = prefix !== undefined && focused && !busy && !disabled && online && dismissed !== draft.text
    ? commands.filter((command) => command.name.startsWith(prefix)) : [];
  const activeIndex = commandIndex < matches.length ? commandIndex : 0;
  const selectedCommand = matches[activeIndex];

  function complete(command: SlashCommand) {
    const text = command.usage;
    onChange({ text });
    setDismissed(text);
    setCommandIndex(0);
    textarea.current?.focus();
    if (text.includes(" ")) requestAnimationFrame(() => {
      const start = text.indexOf("…");
      textarea.current?.setSelectionRange(start, start + 1);
    });
  }
  const imageLimitReached = draft.files.length + oversized.length >= MAX_IMAGES;
  useEffect(() => { setOversized([]); }, [conversationId]);
  useEffect(() => { setOversized((previous) => previous.slice(0, Math.max(0, MAX_IMAGES - draft.files.length))); }, [draft.files.length]);
  const modelDescription = model
    ? `当前模型 ${model}${thinking ? `，推理设置 ${thinking}` : ""}`
    : "模型服务连接中";
  useEffect(() => {
    const input = textarea.current;
    if (!input || CSS.supports("field-sizing", "content")) return;
    input.style.height = "0px";
    input.style.height = `${Math.min(190, Math.max(58, input.scrollHeight))}px`;
  }, [draft.text]);
  function chooseImages(files: File[]) {
    if (disabled) return;
    const accepted: File[] = [];
    const rejected: File[] = [];
    const errors: string[] = [];
    for (const file of files) {
      if (
        !["image/png", "image/jpeg", "image/webp", "image/gif"].includes(
          file.type,
        )
      ) {
        errors.push(`${file.name}：请选择 PNG、JPEG、WebP 或 GIF 图片。`);
      } else if (draft.files.length + oversized.length + accepted.length + rejected.length < MAX_IMAGES) {
        if (file.size > 10 * 1024 * 1024) rejected.push(file);
        else accepted.push(file);
      }
    }
    if (rejected.length) setOversized((previous) => [...previous, ...rejected]);
    if (accepted.length) onAddImages(accepted);
    onError(errors.join("\n"));
  }
  return (
    <div className="composer-region">
      <ScrollToLatest viewport={scrollViewport} body={scrollBody} enabled={hasMessages} hasNewer={hasNewer} onJump={onJump} />
      {taskProgress && <div className="composer-task-progress">{taskProgress}</div>}
      {matches.length > 0 && <ul className="slash-suggestions" id="slash-suggestions" role="listbox" aria-label="斜杠命令">
        {matches.map((command, index) => <li key={command.name} id={`slash-command-${command.name}`} role="option"
          aria-selected={index === activeIndex} onPointerDown={(event) => event.preventDefault()} onClick={() => complete(command)}>
          <strong>/{command.name}</strong><span>{command.description}</span>
        </li>)}
      </ul>}
      <form
        className={`composer ${dragging ? "dragging" : ""}`}
        onSubmit={(event) => {
          event.preventDefault();
          if (!disabled && draft.files.length <= MAX_IMAGES) onSend();
        }}
        onDragEnter={(event) => {
          if (event.dataTransfer.types.includes("Files")) {
            event.preventDefault();
            if (disabled) return;
            dragDepth.current++;
            setDragging(true);
          }
        }}
        onDragOver={(event) => {
          if (event.dataTransfer.types.includes("Files")) {
            event.preventDefault();
            event.dataTransfer.dropEffect = disabled ? "none" : "copy";
          }
        }}
        onDragLeave={(event) => {
          event.preventDefault();
          dragDepth.current = Math.max(0, dragDepth.current - 1);
          if (!dragDepth.current) setDragging(false);
        }}
        onDrop={(event) => {
          event.preventDefault();
          dragDepth.current = 0;
          setDragging(false);
          chooseImages(Array.from(event.dataTransfer.files));
        }}
      >
        {dragging && (
          <div className="drop-overlay">
            <ImagePlus size={25} />
            <span>松开以添加图片</span>
          </div>
        )}
        {(draft.files.length > 0 || oversized.length > 0) && (
          <div className="attachments" aria-label="待发送图片列表">
            {draft.files.map((file, index) => (
              <Attachment
                key={index}
                file={file}
                onImage={onImage}
                onRemove={() =>
                  onChange({
                    files: draft.files.filter(
                      (_, position) => position !== index,
                    ),
                  })
                }
              />
            ))}
            {oversized.map((file, index) => (
              <Attachment key={`oversized-${index}`} file={file} onImage={onImage} oversized
                onRemove={() => setOversized((previous) => previous.filter((_, position) => position !== index))} />
            ))}
          </div>
        )}
        {imageLimitReached && <div className="attachment-count-limit" role="status"><TriangleAlert size={14} aria-hidden="true" />{IMAGE_LIMIT_MESSAGE}</div>}
        <textarea
          ref={(element) => {
            textarea.current = element;
            if (typeof forwardedRef === "function") forwardedRef(element);
            else if (forwardedRef) forwardedRef.current = element;
          }}
          value={draft.text}
          rows={2}
          aria-label="消息"
          aria-controls={matches.length ? "slash-suggestions" : undefined}
          aria-activedescendant={selectedCommand ? `slash-command-${selectedCommand.name}` : undefined}
          placeholder={
            busy ? "任务执行中，也可以先写下一条消息…" : "描述任务，或拖入图片…"
          }
          disabled={disabled}
          onFocus={() => setFocused(true)}
          onBlur={() => { setFocused(false); setCommandIndex(0); }}
          onChange={(event) => {
            setFocused(document.activeElement === event.currentTarget);
            setDismissed(null);
            setCommandIndex(0);
            onChange({ text: event.target.value });
          }}
          onKeyDown={(event) => {
            if (event.nativeEvent.isComposing || event.keyCode === 229) return;
            if (matches.length) {
              if (event.key === "Escape") {
                event.preventDefault(); setDismissed(draft.text); setCommandIndex(0); return;
              }
              if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                event.preventDefault();
                const direction = event.key === "ArrowDown" ? 1 : -1;
                const next = (activeIndex + direction + matches.length) % matches.length;
                setCommandIndex(next);
                document.getElementById(`slash-command-${matches[next].name}`)?.scrollIntoView({ block: "nearest" });
                return;
              }
              if (selectedCommand && (event.key === "Tab" || (event.key === "Enter" && !event.shiftKey && !event.ctrlKey))) {
                event.preventDefault();
                if (event.key === "Enter" && selectedCommand.usage.trim() === `/${selectedCommand.name}`) onExecuteCommand(`/${selectedCommand.name}`);
                else complete(selectedCommand);
                return;
              }
            }
            if (
              event.key !== "Enter"
            ) {
              return;
            }
            if (event.ctrlKey) {
              event.preventDefault();
              const input = event.currentTarget;
              input.setRangeText("\n", input.selectionStart, input.selectionEnd, "end");
              onChange({ text: input.value });
              return;
            }
            if (event.shiftKey) return;
            event.preventDefault();
            if (!busy && online && draft.files.length <= MAX_IMAGES) onSend();
          }}
          onPaste={(event) => {
            if (!event.clipboardData) return;
            const files = Array.from(event.clipboardData.files).filter((item) =>
              item.type.startsWith("image/"),
            );
            if (files.length) {
              if (!event.clipboardData.getData("text/plain"))
                event.preventDefault();
              chooseImages(files);
            }
          }}
        />
        <div className="composer-actions">
          <Tooltip title={imageLimitReached ? IMAGE_LIMIT_MESSAGE : "添加图片，也支持粘贴和拖拽"}><div>
            <input
              ref={fileInput}
              type="file"
              multiple
              accept="image/png,image/jpeg,image/webp,image/gif"
              hidden
              onChange={(event) => {
                chooseImages(Array.from(event.target.files ?? []));
                event.target.value = "";
              }}
            />
            <button
              className="icon-button upload-button"
              type="button"
              aria-label="添加图片"
              disabled={disabled || imageLimitReached}
              onClick={() => fileInput.current?.click()}
            >
              <ImagePlus size={19} />
            </button>
          </div></Tooltip>
          <span className="keyboard-hint">
            Enter 发送 <span>·</span> Shift + Enter 换行
          </span>
          {busy ? (
            <Tooltip title={stopping ? "正在等待当前操作停止" : "停止任务"}><span className="tooltip-button-wrapper"><button
              type="button"
              className="send-button stop-button"
              aria-label="停止任务"
              disabled={!canStop || stopping}
              onClick={(event) => {
                if (event.detail <= 1) onStop();
              }}
            >
              {stopping ? (
                <LoaderCircle className="spin" size={17} />
              ) : (
                <Square size={14} fill="currentColor" />
              )}
            </button></span></Tooltip>
          ) : (
            <Tooltip title={online ? "发送消息" : "当前连接不可用"}><span className="tooltip-button-wrapper"><button
              type="submit"
              className="send-button"
              aria-label="发送消息"
              disabled={
                disabled ||
                !online ||
                draft.files.length > MAX_IMAGES ||
                (!draft.text.trim() && !draft.files.length)
              }
            >
              <ArrowUp size={20} />
            </button></span></Tooltip>
          )}
        </div>
      </form>
      <div className="composer-caption">
        <div className="composer-caption-left">
          <Tooltip title="更改权限">
            <span className="tooltip-button-wrapper">
              <Select<PermissionMode>
                aria-label="工具权限"
                className="composer-permission"
                variant="borderless"
                virtual={false}
                value={permissionMode}
                disabled={permissionChangeDisabled || !online}
                options={[
                  {
                    value: "workspace",
                    label: <span className="composer-permission-label">
                      <Shield size={14} aria-hidden="true" />工作空间
                    </span>,
                  },
                  {
                    value: "full_access",
                    label: <span className="composer-permission-label">
                      <ShieldAlert size={14} aria-hidden="true"
                        className={permissionMode === "full_access" ? "composer-permission-warning" : undefined} />
                      完全权限
                    </span>,
                    disabled: !fullAccessAllowed,
                  },
                ]}
                onChange={onPermissionChange}
              />
            </span>
          </Tooltip>
          {projectControl}
        </div>
        <div className="composer-caption-right">
          {contextControl}
          <span className="tooltip-button-wrapper">
            <button
              type="button"
              className="composer-model"
              aria-label="切换模型"
              aria-description={modelDescription}
              aria-haspopup="dialog"
              disabled={!modelSelectionReady}
              onClick={onSelectModel}
            >
              <span className="composer-model-icon" aria-hidden="true">
                <Cpu size={14} />
              </span>
              <span className="composer-model-name">{model || "连接中…"}</span>
              {thinking && <span className="composer-model-thinking">{thinking}</span>}
              <ChevronDown className="composer-model-chevron" size={14} aria-hidden="true" />
            </button>
          </span>
        </div>
      </div>
    </div>
  );
});

function Attachment({
  file,
  onImage,
  onRemove,
  oversized = false,
}: {
  file: File;
  onImage: (src: string) => void;
  onRemove: () => void;
  oversized?: boolean;
}) {
  const [preview, setPreview] = useState("");
  useEffect(() => {
    const url = URL.createObjectURL(file);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);
  return (
    <div className="attachment-item">
    <div className="attachment">
      <Tooltip title="预览图片"><button
        type="button"
        className="attachment-preview"
        aria-label="预览待发送图片"
        onClick={() => preview && onImage(preview)}
      >
        {preview && <img src={preview} alt="待发送的图片" />}
      </button></Tooltip>
      <div>
        <span>{file.name}</span>
        <small>
          {file.size < 1024 * 1024
            ? `${Math.max(1, Math.round(file.size / 1024))} KB`
            : `${(file.size / 1024 / 1024).toFixed(1)} MB`}
        </small>
      </div>
      <Tooltip title={`移除 ${file.name}`}><button
        type="button"
        className="icon-button"
        aria-label="移除图片"
        onClick={onRemove}
      >
        <X size={15} />
      </button></Tooltip>
    </div>
    {oversized && <span className="attachment-error" role="status">已达图片大小上限，请选择不超过 10 MB 的图片。</span>}
    </div>
  );
}
