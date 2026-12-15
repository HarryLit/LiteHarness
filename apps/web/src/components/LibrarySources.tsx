import type { Message } from "../api";
import { api } from "../api";
import { useEffect, useState } from "react";
import LibraryPreview from "./LibraryPreview";

export type LibrarySource = {
  id: string;
  document_id: string;
  name: string;
  text: string;
  start_line: number;
  end_line: number;
  page?: number | null;
  similarity?: number | null;
  bm25_score?: number | null;
  vector_distance?: number | null;
  fusion_score?: number | null;
};

export function sourcePosition(source: LibrarySource) {
  if (source.page) return `第 ${source.page} 页`;
  return source.start_line === source.end_line
    ? `第 ${source.start_line} 行`
    : `第 ${source.start_line}–${source.end_line} 行`;
}

export function LibraryCitationDialog({ source, onClose }: { source: LibrarySource; onClose: () => void }) {
  const [status, setStatus] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    if (source.document_id) void api<{ status: string }>(`/api/library/sources/${source.document_id}`, { signal: controller.signal })
      .then((item) => setStatus(item.status)).catch(() => undefined);
    return () => controller.abort();
  }, [source.document_id]);
  return <LibraryPreview name={source.name} text={source.text} onClose={onClose} description={<>{sourcePosition(source)}
      {status === "updated" && " · 原文件已更新，以下为回答时的内容"}
      {status === "deleted" && " · 原文件已删除，以下为回答时的内容"}
    </>} />;
}

export function librarySources(messages: Message[]) {
  const sources = new Map<string, LibrarySource>();
  for (const message of messages) {
    if (message.role !== "tool" || !["search_library", "delegate_task", "spawn_agent", "fork_agent"].includes(message.name ?? "")
      || message.status === "error" || message.status === "running") continue;
    let result: unknown;
    try {
      const parsed = JSON.parse(message.content);
      result = message.name === "search_library" ? parsed
        : parsed?.tasks?.flatMap((task: { sources?: LibrarySource[] }) => task.sources ?? []);
    } catch {
      continue;
    }
    if (!Array.isArray(result)) continue;
    for (const row of result) {
      if (row && typeof row.id === "string" && typeof row.text === "string" && typeof row.name === "string"
        && Number.isInteger(row.start_line) && Number.isInteger(row.end_line)) {
        sources.set(row.id, row);
      }
    }
  }
  return sources;
}
