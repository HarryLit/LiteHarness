import { useEffect, useState } from "react";
import { api } from "../api";
import Modal from "./Modal";

type Approval = {
  id: string;
  operation: string;
  target: string;
  child: boolean;
  command: string[] | null;
};

export default function WriteApproval({ runId, onFullAccess }: { runId: string; onFullAccess?: () => Promise<void> }) {
  const [requests, setRequests] = useState<Approval[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const base = `/api/runs/${encodeURIComponent(runId)}/write-approvals`;
  const pending = requests[0];

  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function poll() {
      try {
        const records = await api<Approval[]>(base, { signal: controller.signal });
        if (!controller.signal.aborted) setRequests(records);
      } catch {
        // The run can finish while a request is in flight.
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(poll, 500);
      }
    }
    void poll();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [base]);

  async function decide(decision: "once" | "conversation" | "deny") {
    if (!pending || submitting) return;
    setSubmitting(true);
    setError("");
    try {
      await api(`${base}/${pending.id}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ decision }),
      });
      setRequests((items) => items.filter((item) => item.id !== pending.id));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "提交授权失败。");
    } finally {
      setSubmitting(false);
    }
  }

  async function switchToFullAccess() {
    if (!onFullAccess || submitting) return;
    setSubmitting(true);
    setError("");
    try {
      await onFullAccess();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "切换权限失败。");
    } finally {
      setSubmitting(false);
    }
  }

  if (!pending) return null;
  return <Modal title="操作授权" onClose={() => void decide("deny")} closeLabel="拒绝并关闭" className="write-approval-modal">
    <p>{pending.child ? "子 Agent" : "主 Agent"}申请{pending.operation}</p>
    <p style={{ overflowWrap: "anywhere" }}>{pending.target}</p>
    {pending.command && <p>该目录是命令的启动位置。命令可能访问其他目录。</p>}
    {pending.command && <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: "35vh", overflow: "auto" }}>{JSON.stringify(pending.command, null, 2)}</pre>}
    <p>{pending.command ? "同类请求指在同一目录运行同一命令和参数。" : "同类请求指在同一目录执行相同类型的文件操作。"}</p>
    {error && <p role="alert">{error}</p>}
    {onFullAccess && <button type="button" className="secondary-button" disabled={submitting} onClick={() => void switchToFullAccess()}>切换为完全权限</button>}
    <div className="modal-actions">
      <button type="button" className="secondary-button" disabled={submitting} onClick={() => void decide("deny")}>拒绝</button>
      <button type="button" className="secondary-button" disabled={submitting} onClick={() => void decide("conversation")}>本对话允许同类请求</button>
      <button type="button" className="primary-button" disabled={submitting} onClick={() => void decide("once")}>允许本次</button>
    </div>
  </Modal>;
}
