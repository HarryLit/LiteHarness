export type Server = {
  transport?: "stdio" | "http";
  enabled: boolean;
  command: string;
  args: string[];
  cwd: string;
  timeout_seconds: number;
  env: Record<string, string>;
  env_from: string[];
  url?: string;
  headers?: Record<string, string>;
};

export const emptyServer: Server = {
  enabled: true,
  command: "",
  args: [],
  cwd: ".",
  timeout_seconds: 15,
  env: {},
  env_from: [],
};

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function stringMap(value: unknown, label: string): Record<string, string> {
  if (!isObject(value) || Object.values(value).some((entry) => typeof entry !== "string")) {
    throw new Error(`${label}需为 JSON 对象，且每个值都应为字符串。`);
  }
  return value as Record<string, string>;
}

export function parseMcpImport(text: string): { id: string; name: string; server: Server }[] {
  const raw: unknown = JSON.parse(text.replace(/^\uFEFF/, ""));
  if (!isObject(raw)) throw new Error("请提供 MCP 配置 JSON 对象。");
  const config = raw.mcpServers ?? raw.servers
    ?? (typeof raw.command === "string" || typeof raw.url === "string" ? { mcp_server: raw } : raw);
  if (!isObject(config) || !Object.keys(config).length) {
    throw new Error("配置中没有可导入的 MCP 服务。");
  }
  return Object.entries(config).map(([name, value]) => {
    if (!isObject(value)) throw new Error(`服务「${name}」的配置无效。`);
    const type = value.transport ?? value.type;
    if (type !== undefined && !["stdio", "http", "streamable-http"].includes(String(type))) {
      throw new Error(`服务「${name}」的连接方式不受支持，请使用 stdio 或 Streamable HTTP。`);
    }
    const transport = type === "http" || type === "streamable-http" || (type === undefined && typeof value.url === "string")
      ? "http" : "stdio";
    if (transport === "http" ? typeof value.url !== "string" : typeof value.command !== "string") {
      throw new Error(`服务「${name}」缺少${transport === "http" ? " URL" : "启动命令"}。`);
    }
    if (transport === "stdio" && value.envFile !== undefined) {
      throw new Error(`服务「${name}」引用了 envFile，请将所需变量加入运行环境并填写变量名。`);
    }
    const textList = (field: "args" | "env_from") => {
      const list = value[field] ?? [];
      if (!Array.isArray(list) || list.some((item) => typeof item !== "string"))
        throw new Error(`服务「${name}」的 ${field} 必须是字符串列表。`);
      return list as string[];
    };
    const id = name.toLowerCase().replace(/[^a-z0-9_]+/g, "_").replace(/^_+|_+$/g, "");
    return {
      id: (/^[a-z]/.test(id) ? id : `mcp_${id}`).slice(0, 24),
      name,
      server: {
        ...emptyServer, transport,
        enabled: value.enabled !== false,
        command: typeof value.command === "string" ? value.command : "",
        args: textList("args"),
        cwd: typeof value.cwd === "string" ? value.cwd : ".",
        timeout_seconds: typeof value.timeout_seconds === "number" ? value.timeout_seconds : 15,
        env: stringMap(value.env ?? {}, "环境变量"),
        env_from: textList("env_from"),
        url: typeof value.url === "string" ? value.url : undefined,
        headers: value.headers === undefined ? undefined : stringMap(value.headers, "请求头"),
      },
    };
  });
}
