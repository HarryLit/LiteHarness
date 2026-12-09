import { useEffect, useState } from "react";
import {
  BookOpen,
  Plug,
  Plus,
  PencilLine,
  Trash2,
  LoaderCircle,
} from "lucide-react";
import { Tooltip } from "antd";
import { api } from "../api";
import Modal from "./Modal";

type Skill = {
  id: string;
  name?: string;
  description?: string;
  content?: string;
  enabled?: boolean;
  error?: string;
};
type Server = {
  enabled: boolean;
  command: string;
  args: string[];
  cwd: string;
  timeout_seconds: number;
  env: Record<string, string>;
  env_from: string[];
};
type Status = { id: string; status: string; error?: string; tools: string[] };
const emptyServer: Server = {
  enabled: true,
  command: "",
  args: [],
  cwd: ".",
  timeout_seconds: 15,
  env: {},
  env_from: [],
};

export default function CapabilitySettings({
  kind,
}: {
  kind: "skills" | "mcp";
}) {
  const skillMode = kind === "skills";
  const title = skillMode ? "Skills" : "MCP";
  const Icon = skillMode ? BookOpen : Plug;
  const [items, setItems] = useState<Skill[]>([]);
  const [servers, setServers] = useState<Record<string, Server>>({});
  const [statuses, setStatuses] = useState<Status[]>([]);
  const [restart, setRestart] = useState(false);
  const [loading, setLoading] = useState(true);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [editor, setEditor] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [id, setId] = useState("");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [content, setContent] = useState("");
  const [enabled, setEnabled] = useState(true);
  const [server, setServer] = useState<Server>(emptyServer);
  const [args, setArgs] = useState("");
  const [env, setEnv] = useState("{}");
  const [envFrom, setEnvFrom] = useState("");
  const [formError, setFormError] = useState("");
  async function load() {
    const data = await api<{
      items?: Skill[];
      servers?: Record<string, Server>;
      statuses?: Status[];
      restart_required: boolean;
    }>(`/api/settings/${kind}`);
    setItems(data.items ?? []);
    setServers(data.servers ?? {});
    setStatuses(data.statuses ?? []);
    setRestart(data.restart_required);
  }
  useEffect(() => {
    void load()
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [kind]);
  async function perform(action: () => Promise<unknown>) {
    setWorking(true);
    setError("");
    setNotice("");
    try {
      await action();
      await load();
      setNotice("配置已保存，重启后端后生效。");
    } catch (e) {
      setError(e instanceof Error ? e.message : "操作失败。");
    } finally {
      setWorking(false);
    }
  }
  function edit(identifier = "") {
    setEditor(identifier);
    setId(identifier);
    setFormError("");
    const item = items.find((item) => item.id === identifier);
    setName(item?.name ?? "");
    setDescription(item?.description ?? "");
    setContent(item?.content ?? "");
    setEnabled(item?.enabled ?? true);
    const value = servers[identifier] ?? emptyServer;
    setServer({ ...emptyServer, ...value });
    setArgs((value.args ?? []).join("\n"));
    setEnv(JSON.stringify(value.env ?? {}, null, 2));
    setEnvFrom((value.env_from ?? []).join("\n"));
  }
  async function save() {
    setWorking(true);
    setFormError("");
    try {
      if (
        editor === "" &&
        (skillMode ? items.some((item) => item.id === id) : id in servers)
      )
        throw new Error("该 ID 已存在，请编辑已有配置。");
      const body = skillMode
        ? { name, description, content, enabled }
        : {
            ...server,
            args: args ? args.split("\n") : [],
            env: JSON.parse(env),
            env_from: envFrom
              .split("\n")
              .map((v) => v.trim())
              .filter(Boolean),
          };
      await api(`/api/settings/${kind}/${encodeURIComponent(id)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      await load();
      setEditor(null);
      setNotice("配置已保存，重启后端后生效。");
    } catch (e) {
      setFormError(
        e instanceof SyntaxError
          ? "环境变量需填写有效的 JSON 对象。"
          : e instanceof Error
            ? e.message
            : "保存失败。",
      );
    } finally {
      setWorking(false);
    }
  }
  const entries = skillMode
    ? items
    : Object.entries(servers).map(([id, value]) => ({
        id,
        name: id,
        description: value.command,
        enabled: value.enabled,
      }));
  return (
    <section className="settings-content" aria-labelledby="capability-heading">
      <div className="settings-intro">
        <span className="settings-eyebrow">能力扩展</span>
        <h2 id="capability-heading">{title}</h2>
        <p>
          {skillMode
            ? "管理助手可按需读取的任务方法。"
            : "连接本地 stdio 服务，扩展助手可调用的工具。"}
        </p>
      </div>
      {error && (
        <div className="settings-alert" role="alert">
          {error}
          <button disabled={working} onClick={() => void perform(load)}>
            重新加载
          </button>
        </div>
      )}
      {notice && (
        <p className="settings-notice" role="status">
          {notice}
        </p>
      )}
      {restart && (
        <p className="capability-restart">
          有配置变更待生效，请重启后端。当前任务继续使用已加载的配置。
        </p>
      )}
      <div className="memory-section-header">
        <div>
          <h3>
            {skillMode ? "任务方法" : "已配置的服务"}{" "}
            <span>{entries.length}</span>
          </h3>
        </div>
        <button
          className="primary-button"
          disabled={loading || working}
          onClick={() => edit()}
        >
          <Plus size={16} />
          {skillMode ? "添加 Skill" : "添加服务"}
        </button>
      </div>
      {loading ? (
        <div className="settings-empty" role="status">
          <LoaderCircle className="spin" />
          正在加载…
        </div>
      ) : !entries.length ? (
        <div className="settings-card settings-empty">
          <Icon size={28} />
          <h3>{skillMode ? "还没有 Skill" : "还没有 MCP 服务"}</h3>
          <p>
            {skillMode
              ? "添加方法说明，让助手处理任务时按需读取。"
              : "添加服务的启动命令与参数，保存后重启加载工具。"}
          </p>
        </div>
      ) : (
        <ul className="settings-memory-list">
          {entries.map((item) => {
            const status = statuses.find((value) => value.id === item.id);
            return (
              <li className="settings-card" key={item.id}>
                <div className="memory-item-heading">
                  <div>
                    <h4>{item.name || item.id}</h4>
                    <small className="capability-id">{item.id}</small>
                  </div>
                  <div>
                    <Tooltip title="编辑">
                      <button
                        className="icon-button"
                        aria-label={`编辑 ${item.id}`}
                        disabled={working}
                        onClick={() => edit(item.id)}
                      >
                        <PencilLine size={16} />
                      </button>
                    </Tooltip>
                    <Tooltip title="删除">
                      <button
                        className="icon-button memory-delete"
                        aria-label={`删除 ${item.id}`}
                        disabled={working}
                        onClick={() => setDeleting(item.id)}
                      >
                        <Trash2 size={16} />
                      </button>
                    </Tooltip>
                    <button
                      role="switch"
                      aria-label={`启用 ${item.id}`}
                      aria-checked={Boolean(item.enabled)}
                      className="settings-switch"
                      disabled={working || Boolean((item as Skill).error)}
                      onClick={() =>
                        void perform(() =>
                          api(
                            `/api/settings/${kind}/${encodeURIComponent(item.id)}`,
                            {
                              method: "PUT",
                              headers: { "Content-Type": "application/json" },
                              body: JSON.stringify(
                                skillMode
                                  ? {
                                      name: item.name,
                                      description: item.description,
                                      content: (item as Skill).content,
                                      enabled: !item.enabled,
                                    }
                                  : {
                                      ...servers[item.id],
                                      enabled: !item.enabled,
                                    },
                              ),
                            },
                          ),
                        )
                      }
                    >
                      <span />
                    </button>
                  </div>
                </div>
                <p className="memory-item-content">
                  {(item as Skill).error ?? item.description}
                </p>
                {!skillMode && (
                  <div className="capability-status">
                    <span>
                      {status?.status === "ready"
                        ? "当前已加载"
                        : status?.status === "error"
                          ? "连接失败"
                          : status?.status === "disabled"
                            ? "当前已停用"
                            : "尚未加载"}
                    </span>
                    {status?.error && <p>{status.error}</p>}
                    {Boolean(status?.tools.length) && (
                      <details>
                        <summary>已发现 {status!.tools.length} 个工具</summary>
                        <ul>
                          {status!.tools.map((tool) => (
                            <li key={tool}>{tool}</li>
                          ))}
                        </ul>
                      </details>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
      <p className="settings-footnote">
        {skillMode
          ? "Skill 保存为本地 SKILL.md；关闭后保留内容。CLI 与 Web 共用，重启各自进程生效。"
          : "仅支持 stdio。每次调用使用独立会话。配置写入本地 mcp.json，CLI 与 Web 共用，重启各自进程生效。"}
      </p>
      {editor !== null && (
        <Modal
          title={`${editor ? "编辑" : "添加"}${skillMode ? " Skill" : "服务"}`}
          onClose={() => {
            if (!working) setEditor(null);
          }}
        >
          <form
            className="memory-editor capability-editor"
            onSubmit={(e) => {
              e.preventDefault();
              void save();
            }}
          >
            <label>
              ID
              <input
                data-autofocus
                required
                value={id}
                disabled={working || Boolean(editor)}
                maxLength={skillMode ? 64 : 24}
                pattern={skillMode ? "[a-z0-9][a-z0-9_-]*" : "[a-z][a-z0-9_]*"}
                onChange={(e) => setId(e.target.value)}
              />
            </label>
            {skillMode ? (
              <>
                <label>
                  名称
                  <input
                    required
                    value={name}
                    maxLength={80}
                    onChange={(e) => setName(e.target.value)}
                  />
                </label>
                <label>
                  适用说明
                  <input
                    required
                    value={description}
                    maxLength={300}
                    onChange={(e) => setDescription(e.target.value)}
                  />
                </label>
                <label htmlFor="skill-content">方法内容</label>
                <textarea
                  id="skill-content"
                  required
                  rows={9}
                  value={content}
                  onChange={(e) => setContent(e.target.value)}
                  placeholder="使用 Markdown 描述步骤与完成检查"
                />
                <label className="capability-checkbox">
                  <input
                    type="checkbox"
                    checked={enabled}
                    onChange={(e) => setEnabled(e.target.checked)}
                  />
                  启用 Skill
                </label>
              </>
            ) : (
              <>
                <label>
                  启动命令
                  <input
                    required
                    value={server.command}
                    onChange={(e) =>
                      setServer({ ...server, command: e.target.value })
                    }
                    placeholder="例如 ${PYTHON} 或 npx"
                  />
                </label>
                <label htmlFor="mcp-args">参数（每行一项）</label>
                <textarea
                  id="mcp-args"
                  rows={3}
                  value={args}
                  onChange={(e) => setArgs(e.target.value)}
                  placeholder="examples/mcp_documents_server.py"
                />
                <label>
                  工作目录
                  <input
                    required
                    value={server.cwd}
                    onChange={(e) =>
                      setServer({ ...server, cwd: e.target.value })
                    }
                  />
                </label>
                <label>
                  操作超时（秒）
                  <input
                    required
                    type="number"
                    min={1}
                    max={120}
                    step="any"
                    value={server.timeout_seconds}
                    onChange={(e) =>
                      setServer({
                        ...server,
                        timeout_seconds: Number(e.target.value),
                      })
                    }
                  />
                </label>
                <details>
                  <summary>环境变量</summary>
                  <label htmlFor="mcp-env">固定环境变量（JSON）</label>
                  <textarea
                    id="mcp-env"
                    rows={4}
                    value={env}
                    onChange={(e) => setEnv(e.target.value)}
                    spellCheck={false}
                  />
                  <label htmlFor="mcp-env-from">
                    继承环境变量名称（每行一个）
                  </label>
                  <textarea
                    id="mcp-env-from"
                    rows={2}
                    value={envFrom}
                    onChange={(e) => setEnvFrom(e.target.value)}
                  />
                  <p>凭据建议通过继承环境变量提供。</p>
                </details>
                <label className="capability-checkbox">
                  <input
                    type="checkbox"
                    checked={server.enabled}
                    onChange={(e) =>
                      setServer({ ...server, enabled: e.target.checked })
                    }
                  />
                  启用服务
                </label>
              </>
            )}
            {formError && (
              <p role="alert" className="error-text">
                {formError}
              </p>
            )}
            <div className="modal-actions">
              <button
                type="button"
                className="secondary-button"
                disabled={working}
                onClick={() => setEditor(null)}
              >
                取消
              </button>
              <button className="primary-button" disabled={working}>
                {working ? "保存中…" : "保存配置"}
              </button>
            </div>
          </form>
        </Modal>
      )}
      {deleting && (
        <Modal
          title={`删除${skillMode ? " Skill" : "服务"}`}
          onClose={() => {
            if (!working) setDeleting(null);
          }}
        >
          <p>确定删除「{deleting}」？重启后将不再向助手提供此能力。</p>
          {error && <p role="alert">{error}</p>}
          <div className="modal-actions">
            <button
              className="secondary-button"
              disabled={working}
              onClick={() => setDeleting(null)}
            >
              取消
            </button>
            <button
              className="primary-button danger-button"
              disabled={working}
              onClick={() =>
                void perform(async () => {
                  await api(
                    `/api/settings/${kind}/${encodeURIComponent(deleting)}`,
                    { method: "DELETE" },
                  );
                  setDeleting(null);
                })
              }
            >
              确认删除
            </button>
          </div>
        </Modal>
      )}
    </section>
  );
}
