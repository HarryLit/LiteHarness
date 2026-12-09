import { useState, type ReactNode } from "react";
import Modal from "./Modal";
import { MarkdownView } from "./MessageView";

export default function LibraryPreview({ name, text, description, onClose }: {
  name: string;
  text: string;
  description?: ReactNode;
  onClose: () => void;
}) {
  const [notice, setNotice] = useState("");
  return <Modal title={name} className="library-preview" onClose={onClose}>
    {description && <p className="library-source-position">{description}</p>}
    <div className="markdown library-preview-content" role="region" aria-label="资料正文" tabIndex={0}>
      <MarkdownView content={text} onNotice={setNotice} />
    </div>
    {notice && <p className="library-preview-notice" role="status">{notice}</p>}
  </Modal>;
}
