import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import Modal from "./Modal";

type IndexStatus = {
  model: string | null;
  state: "idle" | "running" | "done" | "failed";
  completed: number;
  total: number | null;
  error: string | null;
};

const indexPath = "/api/memory/reindex";

export default function MemoryIndexControls({ onUpdated }: { onUpdated: () => void }) {
  const [status, setStatus] = useState<IndexStatus | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const last = useRef<IndexStatus | null>(null);
  const refresh = useRef(onUpdated);
  refresh.current = onUpdated;
  const revision = useRef(0);

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      const requestRevision = revision.current;
      try {
        const next = await api<IndexStatus>(indexPath);
        if (!active || requestRevision !== revision.current) return;
        const wasRunning = last.current?.state === "running";
        if (!last.current) setError("");
        last.current = next;
        setStatus(next);
        if (wasRunning && next.state === "done") refresh.current();
      } catch (failure) {
        if (active && !last.current) setError(failure instanceof Error ? failure.message : "无法读取索引状态。");
      } finally {
        if (active) timer = setTimeout(poll, 1500);
      }
    }
    void poll();
    return () => { active = false; clearTimeout(timer); };
  }, []);

  async function updateIndex() {
    revision.current += 1;
    setSubmitting(true);
    setError("");
    try {
      const next = await api<IndexStatus>(indexPath, { method: "POST" });
      revision.current += 1;
      last.current = next;
      setStatus(next);
      setConfirming(false);
      if (next.state === "done") refresh.current();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "无法开始更新索引。");
    } finally {
      setSubmitting(false);
    }
  }

  const running = status?.state === "running";
  return <>
    <div className="memory-setting-row">
      <div>
        <h3>记忆索引</h3>
        <p>{status?.model || "配置向量模型后可更新索引。"}</p>
        {running && <p role="status">{status.total === null ? "正在准备索引…" : `已处理 ${status.completed} / ${status.total} 条记忆`}</p>}
        {status?.state === "done" && <p role="status">{status.completed ? `已更新 ${status.completed} 条记忆的索引。` : "没有需要重新生成向量的记忆。"}</p>}
        {!confirming && (error || status?.error) && <div className="error-text" role="alert">{error || status?.error}</div>}
      </div>
      <button type="button" className="secondary-button" disabled={!status?.model || running || submitting} onClick={() => {
        setError("");
        setConfirming(true);
      }}>{running ? "更新中…" : "更新索引"}</button>
    </div>
    {confirming && <Modal title="更新记忆索引" onClose={() => { if (!submitting) setConfirming(false); }}>
      <div className="memory-editor">
        <p>使用当前向量模型重新处理全局和所有项目的记忆。原文、来源和置顶状态会保留。</p>
        <p>更新期间会暂停记忆读写。如果使用在线向量服务，记忆文本会发送给该服务。</p>
        {error && <p className="error-text" role="alert">{error}</p>}
        <div className="modal-actions">
          <button type="button" className="secondary-button" disabled={submitting} onClick={() => setConfirming(false)}>取消</button>
          <button type="button" className="primary-button" disabled={submitting || running} onClick={() => void updateIndex()}>确认更新</button>
        </div>
      </div>
    </Modal>}
  </>;
}
