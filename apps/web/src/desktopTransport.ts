type BridgeEvent = { type: string; status?: number; headers?: [string, string][]; body?: string; message?: string };
type DesktopChannel = { onmessage: (event: BridgeEvent) => void };
type DesktopCore = {
  Channel: new () => DesktopChannel;
  invoke: (command: string, args: Record<string, unknown>) => Promise<unknown>;
};

function encode(bytes: Uint8Array): string {
  let value = "";
  for (let offset = 0; offset < bytes.length; offset += 0x8000) {
    value += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000));
  }
  return btoa(value);
}

function decode(value: string): Uint8Array {
  return Uint8Array.from(atob(value), (character) => character.charCodeAt(0));
}

export function installDesktopTransport(): void {
  const core = (window as unknown as { __TAURI__?: { core?: DesktopCore } }).__TAURI__?.core;
  if (!core) throw new Error("Desktop 通信组件不可用。");
  document.addEventListener("click", (event) => {
    const target = event.target instanceof Element ? event.target.closest("a[href]") : null;
    if (!(target instanceof HTMLAnchorElement)) return;
    const url = new URL(target.href);
    if ((url.protocol === "http:" || url.protocol === "https:") && url.origin !== location.origin) {
      event.preventDefault();
      void core.invoke("desktop_open_link", { url: url.href });
    }
  });
  const originalFetch = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const request = new Request(input, init);
    const url = new URL(request.url);
    if (url.origin !== location.origin || !url.pathname.startsWith("/api/")) return originalFetch(request);
    const bytes = request.body ? new Uint8Array(await request.arrayBuffer()) : new Uint8Array();
    const headers: [string, string][] = [];
    for (const [name, value] of request.headers) {
      if (["accept", "content-type", "last-event-id"].includes(name.toLowerCase())) headers.push([name, value]);
    }
    const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, "0")).join("");
    const channel = new core.Channel();
    return new Promise<Response>((resolve, reject) => {
      let controller: ReadableStreamDefaultController<Uint8Array> | undefined;
      let started = false;
      let closed = false;
      const cleanup = () => request.signal.removeEventListener("abort", abort);
      const abort = () => {
        void core.invoke("desktop_cancel", { id }).catch(() => undefined);
        const error = new DOMException("请求已取消", "AbortError");
        if (!started) reject(error); else if (!closed) controller?.error(error);
        closed = true;
        cleanup();
      };
      const stream = new ReadableStream<Uint8Array>({
        start(value) { controller = value; },
        cancel() { abort(); },
      });
      channel.onmessage = (event) => {
        if (closed) return;
        if (event.type === "start") {
          started = true;
          const status = event.status ?? 500;
          resolve(new Response([204, 205, 304].includes(status) ? null : stream,
            { status, headers: event.headers }));
        } else if (event.type === "body" && event.body) {
          controller?.enqueue(decode(event.body));
        } else if (event.type === "complete") {
          if (!started) reject(new Error("后端没有返回响应。"));
          else controller?.close();
          closed = true;
          cleanup();
        } else if (event.type === "error" || event.type === "cancelled") {
          const error = new Error(event.message || "Desktop 请求失败。");
          if (!started) reject(error); else controller?.error(error);
          closed = true;
          cleanup();
        }
      };
      if (request.signal.aborted) { abort(); return; }
      request.signal.addEventListener("abort", abort, { once: true });
      void core.invoke("desktop_request", { id, request: { method: request.method, path: url.pathname + url.search,
        headers, body: encode(bytes) }, onEvent: channel }).catch((error: unknown) => {
        if (!closed) { if (!started) reject(error); else controller?.error(error); closed = true; cleanup(); }
      });
    });
  };
}
