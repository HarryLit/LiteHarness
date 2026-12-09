import { useEffect, useRef, useState } from "react";
import { Button, Tag } from "antd";
import { api } from "../api";

type Status = {
  error: string | null; jobs: Record<string, number>;
  recent: { id: string; kind: string; state: string; updated_at: string }[];
};

export default function MemoryCollectionControls({ enabled, onChanged }: { enabled: boolean; onChanged: () => void }) {
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const callback = useRef(onChanged);
  callback.current = onChanged;
  const completed = useRef("");
  useEffect(() => {
    let active = true;
    async function refresh() {
      try {
        const value = await api<Status>("/api/memory/status");
        if (!active) return;
        setStatus(value); setError("");
        const signature = JSON.stringify([value.jobs.done, value.jobs.uncertain, value.jobs.failed]);
        if (completed.current && completed.current !== signature) callback.current();
        completed.current = signature;
      } catch { if (active) setError("暂时无法读取记忆设置。"); }
    }
    void refresh();
    const timer = setInterval(() => void refresh(), 3000);
    return () => { active = false; clearInterval(timer); };
  }, [enabled]);

  const issues = status?.recent.filter((job) => job.state === "uncertain" && ["delete", "manual-delete"].includes(job.kind)) ?? [];
  return <>
    {(error || status?.error) && <p role="alert" className="memory-setting-feedback error-text">{error || "有些记忆暂时无法读取或保存。"}</p>}
    {notice && <p role="status">{notice}</p>}
    {!!issues.length && <details className="memory-setting-feedback"><summary>未完成的删除（{issues.length}）</summary>
      <ul>{issues.map((job) => <li key={job.id}><Tag>删除记忆</Tag> {new Date(job.updated_at).toLocaleString("zh-CN")}
        <Button size="small" disabled={busy} onClick={() => {
          setBusy(true);
          void api<{ state: string }>(`/api/memory/jobs/${encodeURIComponent(job.id)}/reconcile`, { method: "POST" })
            .then((result) => { setNotice(result.state === "done" ? "已确认，请查看记忆列表。" : "暂时无法确认结果。"); callback.current(); }).catch(() => setError("暂时无法确认结果，请重试。")).finally(() => setBusy(false));
        }}>核对结果</Button>
        <Button size="small" danger disabled={busy} onClick={() => {
          setBusy(true);
          void api(`/api/memory/jobs/${encodeURIComponent(job.id)}/retry-delete`, { method: "POST" })
            .then(() => { setNotice("记忆已删除。"); callback.current(); }).catch(() => setError("删除失败，请重试。")).finally(() => setBusy(false));
        }}>重试删除</Button>
      </li>)}</ul>
    </details>}
  </>;
}
