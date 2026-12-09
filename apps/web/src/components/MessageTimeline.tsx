import { useEffect, useId, useLayoutEffect, useRef, useState, type RefObject } from "react";
import { createPortal } from "react-dom";
import type { HistoryIndexItem } from "../useChat";
import type { Message } from "../api";

function HistoryPreview({ item, anchor, id }: { item: HistoryIndexItem; anchor: HTMLButtonElement; id: string }) {
  const preview = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState<{ left: number; top: number } | null>(null);
  useLayoutEffect(() => {
    const update = () => {
      const card = preview.current;
      if (!card || !anchor.isConnected) return;
      const target = anchor.getBoundingClientRect();
      const list = anchor.closest(".message-timeline-list")?.getBoundingClientRect();
      if (list && (target.bottom <= list.top || target.top >= list.bottom)) { setPosition(null); return; }
      setPosition({ left: Math.min(target.right + 8, window.innerWidth - card.offsetWidth - 8),
        top: Math.max(8, Math.min(target.top + target.height / 2 - card.offsetHeight / 2, window.innerHeight - card.offsetHeight - 8)) });
    };
    const list = anchor.closest(".message-timeline-list");
    update();
    list?.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", update);
    return () => { list?.removeEventListener("scroll", update); window.removeEventListener("resize", update); };
  }, [anchor, item]);
  const timestamp = item.created_at ? new Date(item.created_at) : null;
  return createPortal(<div ref={preview} id={id} role="tooltip" className="message-timeline-tooltip"
    style={{ left: position?.left ?? 0, top: position?.top ?? 0, visibility: position ? "visible" : "hidden" }}>
    <div className="message-timeline-preview">
      <strong>{item.preview || (item.image_count ? `[${item.image_count} 张图片]` : "空消息")}</strong>
      {item.reply_preview && <span>{item.reply_preview}</span>}
      {timestamp && !Number.isNaN(timestamp.getTime()) && <time dateTime={item.created_at!}>{timestamp.toLocaleString("zh-CN", timestamp.toDateString() === new Date().toDateString() ? { timeStyle: "short" } : { dateStyle: "short", timeStyle: "short" })}</time>}
    </div>
  </div>, document.body);
}

export default function MessageTimeline({ items, messages, viewport, onSelect, disabled }: {
  items: HistoryIndexItem[]; messages: Message[]; viewport: RefObject<HTMLDivElement | null>;
  onSelect: (id: string) => void; disabled: boolean;
}) {
  const [visible, setVisible] = useState<Set<string>>(() => new Set());
  const [active, setActive] = useState<{ id: string; anchor: HTMLButtonElement } | null>(null);
  const [edges, setEdges] = useState({ top: false, bottom: false });
  const timeline = useRef<HTMLElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const lastItem = useRef<string | undefined>(undefined);
  const pendingLatest = useRef(false);
  const previewId = useId();
  const hovered = active ? items.findIndex((item) => item.id === active.id) : -1;
  useLayoutEffect(() => {
    const element = timeline.current;
    if (!element) return;
    const align = () => {
      const ratio = window.devicePixelRatio || 1;
      const thickness = Math.max(1, Math.round(2 * ratio));
      let row = Math.max(thickness, Math.round(10 * ratio));
      if ((row - thickness) % 2) row++;
      element.style.setProperty("--timeline-mark-height", `${thickness / ratio}px`);
      element.style.setProperty("--timeline-row-height", `${row / ratio}px`);
      element.style.setProperty("--timeline-align-offset", "0px");
      const top = element.getBoundingClientRect().top;
      element.style.setProperty("--timeline-align-offset", `${Math.round(top * ratio) / ratio - top}px`);
    };
    const observer = new ResizeObserver(align);
    observer.observe(element);
    window.addEventListener("resize", align);
    align();
    return () => { observer.disconnect(); window.removeEventListener("resize", align); };
  }, [items.length]);
  useLayoutEffect(() => {
    const element = list.current;
    const latest = items.at(-1)?.id;
    if (!element || !latest) { lastItem.current = latest; return; }
    if (lastItem.current !== latest) {
      pendingLatest.current = true;
      if (element.clientHeight > 0) {
        element.scrollTop = element.scrollHeight;
        pendingLatest.current = false;
      }
    }
    lastItem.current = latest;
  }, [items]);
  useLayoutEffect(() => {
    const element = list.current;
    if (!element) return;
    const update = () => {
      if (pendingLatest.current && element.clientHeight > 0) {
        element.scrollTop = element.scrollHeight;
        pendingLatest.current = false;
      }
      const top = element.scrollTop > 1;
      const bottom = element.scrollHeight - element.clientHeight - element.scrollTop > 1;
      setEdges((previous) => previous.top === top && previous.bottom === bottom ? previous : { top, bottom });
    };
    const observer = new ResizeObserver(update);
    observer.observe(element);
    element.addEventListener("scroll", update, { passive: true });
    update();
    return () => { observer.disconnect(); element.removeEventListener("scroll", update); };
  }, [items.length]);
  useEffect(() => {
    const element = viewport.current;
    if (!element) return;
    let frame = 0;
    const update = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const rect = element.getBoundingClientRect();
        const header = document.querySelector(".topbar")?.getBoundingClientRect();
        const composer = document.querySelector(".composer-region")?.getBoundingClientRect();
        const top = Math.max(rect.top, header?.bottom ?? rect.top);
        const bottom = Math.min(rect.bottom, composer?.top ?? rect.bottom);
        const ids = new Set<string>();
        let previousId: string | undefined;
        let firstId: string | undefined;
        element.querySelectorAll<HTMLElement>("[data-user-message-id]").forEach((node) => {
          const bounds = node.querySelector(".message.user")?.getBoundingClientRect();
          const id = node.dataset.userMessageId;
          if (!bounds || !id) return;
          firstId ??= id;
          if (bounds.top < top) previousId = id;
          if (bounds.bottom > top && bounds.top < bottom) ids.add(id);
        });
        if (!ids.size) {
          const firstIndex = firstId ? items.findIndex((item) => item.id === firstId) : -1;
          const fallback = previousId ?? (firstIndex > 0 ? items[firstIndex - 1].id : !firstId ? items.at(-1)?.id : undefined);
          if (fallback) ids.add(fallback);
        }
        setVisible((previous) => previous.size === ids.size && [...ids].every((id) => previous.has(id)) ? previous : ids);
      });
    };
    const observer = new ResizeObserver(update);
    observer.observe(element);
    const content = element.querySelector(".conversation-content");
    if (content) observer.observe(content);
    element.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", update);
    update();
    return () => { cancelAnimationFrame(frame); observer.disconnect(); element.removeEventListener("scroll", update); window.removeEventListener("resize", update); };
  }, [items, messages, viewport]);
  if (!items.length) return null;
  return <nav ref={timeline} className="message-timeline" aria-label="用户消息历史">
    <div ref={list} className={`message-timeline-list${edges.top ? " has-hidden-top" : ""}${edges.bottom ? " has-hidden-bottom" : ""}`}>
      {items.map((item, index) => <button key={item.id} type="button" className={`message-timeline-mark${visible.has(item.id) ? " visible" : ""}${hovered === index ? " hovered" : hovered >= 0 && Math.abs(hovered - index) <= 3 ? ` neighbor-${Math.abs(hovered - index)}` : ""}`}
          onMouseEnter={(event) => setActive({ id: item.id, anchor: event.currentTarget })} onMouseLeave={() => setActive(null)}
          onFocus={(event) => setActive({ id: item.id, anchor: event.currentTarget })} onBlur={() => setActive(null)}
          aria-label={`定位到第 ${index + 1} 条用户消息：${item.preview || (item.image_count ? "图片消息" : "空消息")}`}
          aria-describedby={active?.id === item.id ? previewId : undefined}
          aria-disabled={disabled} onClick={() => onSelect(item.id)}><span /></button>
      )}
    </div>
    {active && hovered >= 0 && <HistoryPreview item={items[hovered]} anchor={active.anchor} id={previewId} />}
  </nav>;
}
