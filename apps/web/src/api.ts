export type Project = { id: string; name: string; folders: string[]; effective_folders: string[]; created_at: string; updated_at: string };

export type Thread = {
  id: string;
  title: string;
  updated_at: string;
  status: string;
  active_run_id: string | null;
  project_id: string | null;
  use_library?: boolean;
  pinned: boolean;
  workspace_folders: string[] | null;
  project_locked: boolean;
};

export type ModelChoice = { provider: string; model: string; thinking: string };
export type ModelOption = {
  id: string;
  name: string;
  vision: boolean | null;
  thinking: string[];
  thinking_default: string;
  thinking_title: string;
  thinking_labels: Record<string, string>;
  thinking_budget: { min: number; max?: number } | null;
  thinking_source: string | null;
  thinking_legacy: Record<string, string>;
};

export function supportsThinking(model: ModelOption, value: string) {
  if (model.thinking.includes(value)) return true;
  const budget = model.thinking_budget;
  if (!budget || !/^budget:[0-9]{1,15}$/.test(value)) return false;
  const amount = Number(value.slice("budget:".length));
  return amount >= budget.min && (budget.max === undefined || amount <= budget.max);
}
export type ModelProvider = {
  id: string;
  name: string;
  available: boolean;
  key_env: string;
  default_model: string;
  models: ModelOption[];
};
export type ModelCatalog = { providers: ModelProvider[]; default: ModelChoice };

export type SessionUsage = {
  request_count: number; input_tokens: number; output_tokens: number;
  cached_tokens: number; uncached_tokens: number; cache_hit_rate: number;
  cache_unknown_requests: number; input_unknown_requests: number;
  output_unknown_requests: number; pending_requests: number; historical_incomplete: boolean;
};

export type ContextUsage = {
  project_id?: string | null;
  session_usage: SessionUsage;
  max_context_window: number | null; max_output_tokens: number | null;
  context_window_steps: number[]; limits_source: string | null; limits_note: string | null;
  output_reserve_steps: number[];
  requests: {
    message_id: string; provider?: string; model?: string;
    input_tokens: number | null; output_tokens: number | null;
    cached_tokens: number | null; uncached_tokens: number | null; cache_hit_rate: number | null;
  }[];
  message_count: number; image_count: number; input_tokens_estimate: number;
  tool_tokens_estimate: number; output_reserve: number; total_tokens_estimate: number;
  context_window: number | null; remaining_estimate: number | null; over_window_estimate: boolean;
  last_usage: { input_tokens: number; output_tokens: number; total_tokens: number } | null;
};

export type RunTiming = {
  id: string;
  project_id?: string | null;
  started_at: string;
  finished_at: string | null;
  elapsed_ms?: number | null;
  status: string;
  plan?: { id: string; title: string; status: "pending" | "running" | "done" | "failed"; note?: string }[];
};

export type Message = {
  id: string;
  role: "user" | "assistant" | "tool" | "compact";
  created_at?: string;
  content: string;
  thinking: string;
  images: string[];
  status: string;
  name?: string;
  args?: Record<string, unknown>;
  run?: RunTiming;
};

export type PermissionMode = "workspace" | "full_access";

export type RunEvent = {
  permission_mode?: PermissionMode;
  status?: string;
  type: string;
  run_id?: string;
  thread_id?: string;
  project_id?: string | null;
  message_id?: string;
  text?: string;
  thinking?: string;
  message?: Message | string;
  messages?: Message[];
  replaced_ids?: string[];
  replace_id?: string;
  run?: RunTiming;
};

export async function api<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(path, options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(
      typeof body.detail === "string"
        ? body.detail
        : `请求失败（${response.status}）`,
    );
  }
  return response.json();
}

export async function consumeEvents(
  response: Response,
  onEvent: (event: RunEvent) => void,
) {
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(
      typeof body.detail === "string"
        ? body.detail
        : `请求失败（${response.status}）`,
    );
  }
  if (!response.body) throw new Error("浏览器无法读取响应流。");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let terminal = false;
  function dispatch(line: string) {
    if (!line.trim()) return;
    const event = JSON.parse(line) as RunEvent;
    if (["done", "error", "cancelled"].includes(event.type)) terminal = true;
    onEvent(event);
  }
  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";
      for (const line of lines) dispatch(line);
      if (done) break;
    }
    dispatch(buffer);
    if (!terminal) throw new Error("响应连接已中断，请检查任务状态。");
  } finally {
    if (!terminal) await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}

export function imageData(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error("无法读取图片。"));
    reader.readAsDataURL(file);
  });
}
