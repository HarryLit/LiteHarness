import { useEffect, useState } from "react";
import { api } from "../api";
import type { ContextUsage, ModelChoice, Message, SessionUsage } from "../api";
import { formatTokens } from "../formatTokens";
import ContextDetails from "./ContextDetails";

type SummaryPreview = { token: string; summary: string; retained_messages: number };

function requestSummaryPreview(threadId: string, choice: ModelChoice) {
  return api<SummaryPreview>(`/api/threads/${threadId}/summary/preview`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(choice) });
}

export default function ContextPanel({ threadId, choice, usage, busy, onUpdated, onCompacted }: {
  threadId: string | null; choice: ModelChoice | null; usage: ContextUsage | null; busy: boolean; onUpdated: () => Promise<void>; onCompacted: (threadId: string, message: Message) => void;
}) {
  const [windowSize, setWindowSize] = useState(usage?.context_window?.toString() ?? "");
  const [reserve, setReserve] = useState(String(usage?.output_reserve ?? 4096));
  const [editing, setEditing] = useState(false);
  const [preview, setPreview] = useState<SummaryPreview | null>(null);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [liveUsage, setLiveUsage] = useState<{ threadId: string; data: SessionUsage }>();
  useEffect(() => {
    if (!threadId) return;
    const controller = new AbortController();
    let timer: number;
    async function poll() {
      if (!threadId) return;
      try {
        const data = await api<SessionUsage>(`/api/threads/${encodeURIComponent(threadId)}/usage`,
          { signal: controller.signal });
        if (!controller.signal.aborted) setLiveUsage({ threadId, data });
      } catch {
        // Keep the last snapshot during a transient connection failure.
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(poll, 1500);
      }
    }
    timer = window.setTimeout(poll, 1500);
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [threadId]);
  useEffect(() => {
    if (usage && !editing) {
      setWindowSize(usage.context_window?.toString() ?? "");
      setReserve(String(usage.output_reserve));
    }
  }, [usage, editing]);
  async function perform(action: () => Promise<void>) {
    setWorking(true); setError(""); setNotice("");
    try { await action(); } catch (error) { setError(error instanceof Error ? error.message : "操作失败。"); }
    finally { setWorking(false); }
  }
  const disabled = working || busy || !usage;
  const steps = usage?.context_window_steps ?? [];
  const reserveSteps = (usage?.output_reserve_steps ?? []).filter((value) => !windowSize || value < Number(windowSize));
  function changeWindow(value: number) {
    setEditing(true);
    setWindowSize(String(value));
    if (value <= Number(reserve)) setReserve(String(value - 4096));
  }
  const tokens = (value: number | null) => value === null ? "未返回" : `${formatTokens(value)} tok`;
  const session = liveUsage?.threadId === threadId ? liveUsage.data : usage?.session_usage;
  const average = (total: number, unknown: number) => {
    const count = (session?.request_count ?? 0) - unknown;
    return count > 0 ? tokens(total / count) : "暂无数据";
  };
  return <div className="context-panel">
    {error && <p role="alert" className="error-text">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {usage && <div className={`context-overview${usage.over_window_estimate ? " is-over" : ""}`}>
      <div className="context-overview-label"><span>上下文用量 <small>估算</small></span>
        <strong>{usage.context_window ? `${(usage.input_tokens_estimate / usage.context_window * 100).toFixed(1)}%` : "—"}</strong></div>
      <div className="context-overview-value">{tokens(usage.input_tokens_estimate)} <span>/ {tokens(usage.context_window)}</span></div>
      <div className="context-meter" aria-hidden="true"><span style={{ width: `${Math.min(100, Math.max(0, usage.context_window ? usage.input_tokens_estimate / usage.context_window * 100 : 0))}%` }} /></div>
      {usage.over_window_estimate && <p className="context-warning">加上输出预留后预计超出窗口，建议生成摘要或调整设置。</p>}
    </div>}
    {!usage && <p className="context-muted">正在加载用量…</p>}
    {usage && <>
    <section className="context-settings" aria-label="窗口设置">
    {steps.length > 0 ? <div className="context-window-control">
      <label htmlFor="context-window-slider">上下文窗口（token）<output>{tokens(Number(windowSize))}</output></label>
      <input id="context-window-slider" type="range" min="0" max={steps.length - 1} step="1"
        value={Math.max(0, steps.indexOf(Number(windowSize)))}
        aria-valuemin={steps[0]} aria-valuemax={steps[steps.length - 1]} aria-valuenow={Number(windowSize)}
        aria-valuetext={tokens(Number(windowSize))}
        onChange={(event) => changeWindow(steps[Number(event.target.value)])} disabled={disabled} />
      <div className="context-slider-bounds"><span>{tokens(8192)}</span><span>{tokens(usage?.max_context_window ?? null)}（模型上限）</span></div>
    </div> : <label>上下文窗口（token）<input type="number" min="8192" step="4096" value={windowSize} onChange={(e) => changeWindow(Number(e.target.value))} disabled={disabled} /></label>}
    {reserveSteps.length > 0 ? <div className="context-window-control">
      <label htmlFor="output-reserve-slider">输出预留（token）<output>{tokens(Number(reserve))}</output></label>
      <input id="output-reserve-slider" type="range" min="0" max={reserveSteps.length - 1} step="1"
        value={Math.max(0, reserveSteps.indexOf(Number(reserve)))}
        aria-valuemin={reserveSteps[0]} aria-valuemax={reserveSteps[reserveSteps.length - 1]} aria-valuenow={Number(reserve)}
        aria-valuetext={tokens(Number(reserve))}
        onChange={(event) => { setEditing(true); setReserve(String(reserveSteps[Number(event.target.value)])); }} disabled={disabled || reserveSteps.length === 1} />
      <div className="context-slider-bounds"><span>{tokens(4096)}</span><span>{tokens(reserveSteps[reserveSteps.length - 1])}</span></div>
    </div> : <label>输出预留（token）<input type="number" min="4096" step="4096" value={reserve} onChange={(e) => { setEditing(true); setReserve(e.target.value); }} disabled={disabled} /></label>}
    <div className="context-actions">
    <button className="context-save" disabled={disabled || !choice} onClick={() => void perform(async () => {
      await api("/api/context/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...choice, context_window: windowSize ? Number(windowSize) : null, output_reserve: Number(reserve) }) });
      await onUpdated(); setEditing(false); setNotice("模型窗口设置已保存。");
    })}>保存窗口设置</button>
    <button className="context-reset" disabled={disabled || !choice || !usage?.max_context_window} onClick={() => void perform(async () => {
      await api("/api/context/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...choice, context_window: null, output_reserve: null }) });
      await onUpdated(); setEditing(false); setNotice("已恢复模型默认窗口与输出预留。");
    })}>恢复模型默认</button>
    </div>
    </section>
    <section className="context-summary-section" aria-label="主动摘要">
    <div><h3>压缩上下文</h3><p className="context-muted">先预览再应用，保留原始聊天记录。</p></div>
    <button disabled={disabled || !threadId || !choice} onClick={() => void perform(async () => {
      setPreview(null);
      if (threadId && choice) setPreview(await requestSummaryPreview(threadId, choice));
      await onUpdated();
    })}>{working ? "正在处理…" : "生成摘要预览"}</button>
    {preview && <div className="context-summary-result"><pre className="summary-preview">{preview.summary}</pre><p>另保留最近一轮 {preview.retained_messages} 条消息。</p>
      <button disabled={disabled} onClick={() => void perform(async () => {
        const applied = await api<{ record: Message }>(`/api/threads/${threadId}/summary/apply`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token: preview.token }) });
        if (threadId) onCompacted(threadId, applied.record);
        setPreview(null); await onUpdated(); setNotice("已应用摘要，原始聊天记录保留。");
      })}>应用此摘要</button></div>}
    </section>
    <div className="context-cache-summary"><span>当前会话 · 缓存命中率</span>
      <strong>{`${((session?.cache_hit_rate ?? 0) * 100).toFixed(1)}%`}</strong></div>
    <ContextDetails title="请求明细" meta={`${session?.request_count ?? 0} 次`}>
      <dl className="request-usage-summary" aria-label="会话累计用量">
        <dt>API 请求</dt><dd>{session?.request_count ?? 0} 次{session?.pending_requests ? ` · ${session.pending_requests} 次处理中` : ""}</dd>
        <dt>累计输入</dt><dd>{tokens(session?.input_tokens ?? 0)}</dd>
        <dt>累计输出</dt><dd>{tokens(session?.output_tokens ?? 0)}</dd>
        <dt>缓存命中</dt><dd>{tokens(session?.cached_tokens ?? 0)}</dd>
        <dt>缓存未命中</dt><dd>{tokens(session?.uncached_tokens ?? 0)}</dd>
        <dt>平均输入 / 次</dt><dd>{average(session?.input_tokens ?? 0, session?.input_unknown_requests ?? 0)}</dd>
        <dt>平均输出 / 次</dt><dd>{average(session?.output_tokens ?? 0, session?.output_unknown_requests ?? 0)}</dd>
      </dl>
      {Boolean(session?.input_unknown_requests || session?.output_unknown_requests) && <p className="context-muted">部分请求未返回完整用量，累计值仅含已收到的计数。</p>}
    </ContextDetails>
    </>}
    <ContextDetails title="统计与设置说明">
      {usage && <dl>
        <dt>API 请求 / 图片</dt><dd>{session?.request_count ?? 0} / {usage.image_count}</dd>
        <dt>工具占用估算</dt><dd>{tokens(usage.tool_tokens_estimate)}</dd>
        <dt>含输出预留</dt><dd>{tokens(usage.total_tokens_estimate)}</dd>
        <dt>估算剩余容量</dt><dd>{tokens(usage.remaining_estimate)}</dd>
      </dl>}
      <p>用量包含系统提示、工具与图片，为估算值。实际输入、输出及缓存用量以供应商响应为准；缓存仍占上下文窗口。</p>
      <p>累计值包含当前会话全部模型请求、工具循环和摘要调用；未返回缓存字段的请求按未命中展示，后台保留未知标记。平均值只计算返回了相应用量的请求。</p>
      <p>窗口最低 8K tok，输出预留最低 4K tok，步长 4K tok；末档不足一步时合并。预留不小于窗口时，自动降至窗口减 4K tok。K = 1024，M = 1024K。</p>
      <p>默认预留模型最大输出 {tokens(usage?.max_output_tokens ?? null)}，仅用于容量估算，不改变生成参数。设置对当前模型的所有会话生效。</p>
      <p>摘要会调用当前模型，应用后保留最近一轮完整消息；原始聊天记录仍可查看和导出。</p>
      {usage?.limits_source && <p><a href={usage.limits_source} target="_blank" rel="noreferrer">模型官方限制文档 ↗</a></p>}
      {usage?.limits_note && <p>{usage.limits_note}</p>}
    </ContextDetails>
  </div>;
}
