import { useEffect, useRef, type ReactNode } from "react";
import { X } from "lucide-react";
import type { ContextUsage } from "../api";
import { formatTokens } from "../formatTokens";
import ContextRing from "./ContextRing";

export default function ContextControl({ usage, open, onOpenChange, disabled, children }: {
  usage: ContextUsage | null; open: boolean; onOpenChange: (open: boolean) => void;
  disabled: boolean; children: ReactNode;
}) {
  const trigger = useRef<HTMLButtonElement>(null);
  const popup = useRef<HTMLElement>(null);
  const percent = usage?.context_window ? usage.input_tokens_estimate / usage.context_window * 100 : null;
  useEffect(() => {
    if (!open) return;
    const outside = (event: PointerEvent) => {
      const target = event.target as Node;
      if (!trigger.current?.contains(target) && !popup.current?.contains(target)) onOpenChange(false);
    };
    const keyboard = (event: KeyboardEvent) => {
      if (event.key === "Escape") { event.stopPropagation(); onOpenChange(false); trigger.current?.focus(); }
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", keyboard);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", keyboard);
    };
  }, [open, onOpenChange]);
  return <div className="context-control">
    <button ref={trigger} type="button" className={`context-trigger${usage?.over_window_estimate ? " over-window" : ""}`}
      aria-label="上下文管理" aria-haspopup="dialog" aria-expanded={open} aria-controls={open ? "context-popup" : undefined}
      disabled={disabled} onClick={() => onOpenChange(!open)}>
      <ContextRing percent={percent} />
      <span>已使用 {usage ? formatTokens(usage.input_tokens_estimate) : "—"} tok / {usage?.context_window ? `${formatTokens(usage.context_window)} tok` : usage ? "未配置" : "加载中…"}</span>
    </button>
    {open && <section ref={popup} id="context-popup" className="context-popup" role="dialog" aria-labelledby="context-popup-title">
      <div className="context-popup-heading"><h2 id="context-popup-title">上下文管理</h2>
        <button type="button" className="icon-button" aria-label="关闭弹窗" onClick={() => { onOpenChange(false); trigger.current?.focus(); }}><X size={16} /></button>
      </div>
      {children}
    </section>}
  </div>;
}
