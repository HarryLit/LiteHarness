import { useState } from "react";
import { ChevronRight, Minimize2 } from "lucide-react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Message } from "../api";
import Modal from "./Modal";

export default function CompactRecord({ message }: { message: Message }) {
  const [open, setOpen] = useState(false);
  return <div className="compact-record">
    <button className="compact-record-button" onClick={() => setOpen(true)}>
      <Minimize2 size={14} aria-hidden="true" />
      <span>compact 已经压缩</span>
      <ChevronRight size={14} aria-hidden="true" />
    </button>
    {open && <Modal title="压缩后的摘要" className="compact-summary-dialog" onClose={() => setOpen(false)}>
      {message.created_at && <time className="compact-record-time" dateTime={message.created_at}>{new Date(message.created_at).toLocaleString("zh-CN", { hour12: false })}</time>}
      <div className="markdown compact-summary"><ReactMarkdown remarkPlugins={[remarkGfm]} components={{ a: ({ children, href }) => <a href={href} target="_blank" rel="noopener noreferrer">{children}</a> }}>{message.content}</ReactMarkdown></div>
    </Modal>}
  </div>;
}
