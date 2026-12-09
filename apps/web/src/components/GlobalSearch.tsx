import { useEffect, useRef, useState } from "react";
import { LoaderCircle, MessageSquare, Search } from "lucide-react";
import type { Thread } from "../api";
import Modal from "./Modal";

type Result = {thread: Thread; preview: string};

function highlight(text: string, query: string) {
  const needle = query.trim().toLocaleLowerCase();
  if (!needle) return text;
  const lower = text.toLocaleLowerCase();
  const parts = [];
  let start = 0;
  let match = lower.indexOf(needle);
  while (match !== -1) {
    parts.push(text.slice(start, match), <mark key={match}>{text.slice(match, match + needle.length)}</mark>);
    start = match + needle.length;
    match = lower.indexOf(needle, start);
  }
  parts.push(text.slice(start));
  return parts;
}

export default function GlobalSearch({onClose, onSelect}: {
  onClose: () => void; onSelect: (id: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<Result[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [active, setActive] = useState(0);
  const results = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError(""); setActive(0);
    const timer = window.setTimeout(async () => {
      try {
        const response = await fetch(`/api/search/threads?${new URLSearchParams({q:query})}`, {signal:controller.signal});
        if (!response.ok) throw new Error("搜索失败，请重试。");
        const result = await response.json();
        if (!controller.signal.aborted) setItems(result.items);
      } catch (failure) {
        if (!controller.signal.aborted) { setError(failure instanceof Error ? failure.message : "搜索失败"); setItems([]); }
      } finally { if (!controller.signal.aborted) setLoading(false); }
    }, query ? 200 : 0);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [query]);
  useEffect(() => { results.current?.querySelector(`[data-result-index="${active}"]`)?.scrollIntoView({block:"nearest"}); }, [active]);
  return <Modal title="全局搜索" onClose={onClose}>
    <div className="global-search-content">
      <div className="global-search-input"><Search size={20}/><input data-autofocus type="search" aria-label="搜索对话" placeholder="搜索所有对话的标题和内容…" value={query} maxLength={200}
        onChange={(event) => setQuery(event.target.value)} onKeyDown={(event) => {
          if (loading || !items.length) return;
          if (event.key === "ArrowDown" || event.key === "ArrowUp") { event.preventDefault(); setActive((value) => (value + (event.key === "ArrowDown" ? 1 : -1) + items.length) % items.length); }
          if (event.key === "Enter") { event.preventDefault(); onSelect(items[active].thread.id); }
        }}/>{loading && <LoaderCircle size={16} className="spin"/>}</div>
      <div className="global-search-categories"><button type="button" aria-pressed="true">对话</button></div>
      <div className="global-search-results" ref={results} aria-label="对话搜索结果" aria-busy={loading}>
        {error && <p role="alert">{error}</p>}
        {!loading && !error && !items.length && <div className="global-search-empty">{query.trim() ? "没有找到相关对话" : "还没有对话"}</div>}
        {!query.trim() && items.length > 0 && <div className="global-search-caption">最近对话</div>}
        {!loading && items.map(({thread, preview}, index) => <button key={thread.id} className={`global-search-result ${index === active ? "active" : ""}`} data-result-index={index} onMouseEnter={() => setActive(index)} onClick={() => onSelect(thread.id)}>
          <MessageSquare size={17}/><span><strong>{highlight(thread.title, query)}</strong>{preview && <p>{highlight(preview, query)}</p>}</span>
        </button>)}
      </div>
      <div className="global-search-footer"><span>↑ ↓ 选择 · Enter 打开</span><span>Esc 关闭</span></div>
    </div>
  </Modal>;
}
