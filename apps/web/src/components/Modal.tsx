import { useLayoutEffect, useRef } from "react";
import type { ReactNode } from "react";
import { X } from "lucide-react";

export default function Modal({
  title,
  children,
  onClose,
  image = false,
  closeLabel = "关闭弹窗",
  returnTo,
  className = "",
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  image?: boolean;
  closeLabel?: string;
  returnTo?: HTMLElement | null;
  className?: string;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const returnFocus = useRef(
    returnTo ?? (document.activeElement as HTMLElement | null),
  );
  useLayoutEffect(() => {
    const element = dialog.current;
    element?.showModal();
    const initial =
      element?.querySelector<HTMLInputElement>("[data-autofocus]");
    initial?.focus({ preventScroll: true });
    initial?.select();
    return () => {
      element?.close();
      if (returnFocus.current?.isConnected)
        returnFocus.current.focus({ preventScroll: true });
    };
  }, []);
  return (
    <dialog
      ref={dialog}
      className={`modal ${image ? "image-modal" : ""} ${className}`}
      aria-label={title}
      onCancel={(event) => {
        // File inputs emit a bubbling cancel event when their picker is dismissed.
        if (event.target !== event.currentTarget) return;
        event.preventDefault();
        onClose();
      }}
      onClick={(event) => {
        if (event.target === dialog.current) {
          const bounds = dialog.current.getBoundingClientRect();
          if (
            event.clientX < bounds.left ||
            event.clientX > bounds.right ||
            event.clientY < bounds.top ||
            event.clientY > bounds.bottom
          )
            onClose();
        }
      }}
    >
      <div className="modal-header">
        <h2>{title}</h2>
        <button
          type="button"
          className="icon-button"
          aria-label={closeLabel}
          onClick={onClose}
        >
          <X size={19} />
        </button>
      </div>
      {children}
    </dialog>
  );
}
