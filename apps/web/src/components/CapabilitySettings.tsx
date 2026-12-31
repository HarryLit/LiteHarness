import { useEffect, useState } from "react";
import {
  BookOpen,
  Plug,
  Plus,
  PencilLine,
  Trash2,
  LoaderCircle,
} from "lucide-react";
import { Checkbox, Input, Segmented, Select, Tooltip } from "antd";
import { api } from "../api";
import Modal from "./Modal";
import { emptyServer, parseMcpImport, stringMap, type Server } from "./mcpSettings";

type Skill = {
  id: string;
  name?: string;
  description?: string;
  content?: string;
  enabled?: boolean;
  error?: string;
};
type Status = { id: string; status: string; error?: string; tools: string[] };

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
  const [headers, setHeaders] = useState("{}");
  const [addMode, setAddMode] = useState<"import" | "manual">("import");
  const [skillFiles, setSkillFiles] = useState<File[]>([]);
  const [configText, setConfigText] = useState("");
  const [configEntries, setConfigEntries] = useState<ReturnType<typeof parseMcpImport>>([]);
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
  function fillServer(value: Server) {
    setServer(value);
    setArgs((value.args ?? []).join("\n"));
    setEnv(JSON.stringify(value.env ?? {}, null, 2));
    setEnvFrom((value.env_from ?? []).join("\n"));
    setHeaders(JSON.stringify(value.headers ?? {}, null, 2));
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
    setAddMode("import");
    setSkillFiles([]);
    setConfigText("");
    setConfigEntries([]);
    fillServer({ ...emptyServer, ...servers[identifier] });
  }
  function applyConfig(entry: ReturnType<typeof parseMcpImport>[number]) {
    setId(entry.id);
    fillServer(entry.server);
    setAddMode("manual");
  }
  function readConfig() {
    setFormError("");
    try {
      const entries = parseMcpImport(configText);
      setConfigEntries(entries);
      if (entries.length === 1) applyConfig(entries[0]);
    } catch (failure) {
      setConfigEntries([]);
      setFormError(failure instanceof SyntaxError ? "请输入有效的 MCP 配置 JSON。" : (failure as Error).message);
    }
  }
  async function save() {
    setWorking(true);
    setFormError("");
    try {
      if (skillMode && editor === "" && addMode === "import") {
        const paths = skillFiles.map(file => file.webkitRelativePath
          ? file.webkitRelativePath.split("/").slice(1).join("/") : file.name);
        if (!paths.includes("SKILL.md")) throw new Error("请选择 SKILL.md，或选择包含它的 Skill 根目录。");
        if (skillFiles.length > 100 || skillFiles.reduce((size, file) => size + file.size, 0) > 8 * 1024 * 1024)
          throw new Error("最多可导入 100 个文件，总大小不超过 8 MiB。");
        const body = new FormData();
        body.append("paths", JSON.stringify(paths));
        for (const file of skillFiles) body.append("files", file);
        await api("/api/settings/skills/import", { method: "POST", body });
        await load();
        setEditor(null);
        setNotice("Skill 已导入，重启后端后生效。");
        return;
      }
      if (
        editor === "" &&
        (skillMode ? items.some((item) => item.id === id) : id in servers)
      )
        throw new Error("该 ID 已存在，请编辑已有配置。");
      const body = skillMode
        ? { name, description, content, enabled }
        : server.transport === "http"
          ? {
              ...emptyServer, transport: "http", enabled: server.enabled,
              url: server.url?.trim(), timeout_seconds: server.timeout_seconds,
              headers: stringMap(JSON.parse(headers), "请求头"),
            }
          : {
            ...emptyServer, transport: server.transport, enabled: server.enabled,
            command: server.command.trim(), cwd: server.cwd.trim() || ".",
            timeout_seconds: server.timeout_seconds,
            args: args === server.args.join("\n") ? server.args : args ? args.split("\n") : [],
            env: stringMap(JSON.parse(env), "环境变量"),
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
          ? "环境变量和请求头需填写有效的 JSON 对象。"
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
        description: value.transport === "http" ? value.url : value.command,
        enabled: value.enabled,
      }));
  return (
    <section className="settings-content" aria-labelledby="capability-heading">
      <div className="settings-intro">
        <span className="settings-eyebrow">能力扩展</span>
        <h2 id="capability-heading">{title}</h2>
        <p>
          {skillMode
            ? "导入 Agent Skills 文件或目录，供助手按需使用。"
            : "连接本地 stdio 或 Streamable HTTP 服务，扩展助手可调用的工具。"}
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
              ? "选择已有的 SKILL.md 或完整 Skill 目录。"
              : "导入服务提供的 JSON 配置，或填写命令和连接地址。"}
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
          ? "Skill 保存在本地，重启后加载。CLI 与 Web 共用，Desktop 使用自己的配置目录。"
          : "配置写入本地 mcp.json，重启后加载。CLI 与 Web 共用，Desktop 使用自己的配置目录。"}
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
              if (!skillMode && editor === "" && addMode === "import") {
                if (configText.trim()) readConfig();
                return;
              }
              void save();
            }}
          >
            {editor === "" && (
              <Segmented<"import" | "manual">
                aria-label="添加方式"
                block value={addMode} onChange={value => { setAddMode(value); setFormError(""); }}
                options={[
                  { label: skillMode ? "导入 Skill" : "导入 JSON", value: "import" },
                  { label: skillMode ? "手动编写" : "手动配置", value: "manual" },
                ]}
              />
            )}
            {editor === "" && addMode === "import" ? (
              skillMode ? (
                <>
                  <p>名称和适用说明会从 SKILL.md 读取。包含 scripts、references 或 assets 时，请选择整个目录。</p>
                  <label>
                    选择 SKILL.md
                    <input type="file" accept=".md" onChange={e => {
                      setSkillFiles(Array.from(e.currentTarget.files ?? []));
                      e.currentTarget.value = "";
                    }} />
                  </label>
                  <label>
                    选择 Skill 文件夹
                    <input type="file" {...{ webkitdirectory: "" }} onChange={e => {
                      setSkillFiles(Array.from(e.currentTarget.files ?? []));
                      e.currentTarget.value = "";
                    }} />
                  </label>
                  {skillFiles.length > 0 && (
                    <p role="status">{skillFiles[0].webkitRelativePath.split("/")[0] || skillFiles[0].name} · {skillFiles.length} 个文件</p>
                  )}
                </>
              ) : (
                <>
                  <p>粘贴服务提供的配置，或选择 JSON 文件。支持 mcpServers、servers 和单个服务配置。</p>
                  <label>
                    选择 JSON 文件
                    <input type="file" accept=".json,application/json" onChange={async e => {
                      const file = e.currentTarget.files?.[0];
                      e.currentTarget.value = "";
                      if (!file) return;
                      try {
                        if (file.size > 65536) throw new Error("JSON 文件不能超过 64 KiB。");
                        setConfigText(await file.text());
                        setConfigEntries([]);
                        setFormError("");
                      } catch (failure) {
                        setFormError((failure as Error).message);
                      }
                    }} />
                  </label>
                  <label>
                    MCP 配置 JSON
                    <Input.TextArea aria-label="MCP 配置 JSON" rows={5} value={configText} spellCheck={false} maxLength={65536}
                      onChange={e => { setConfigText(e.target.value); setConfigEntries([]); }} />
                  </label>
                  {configEntries.length > 1 && (
                    <label>
                      选择要添加的服务
                      <Select aria-label="选择要添加的服务" placeholder="选择一项" virtual={false}
                        getPopupContainer={element => element.closest("dialog") ?? element.parentElement!}
                        options={configEntries.map(({ name }, index) => ({ label: name, value: index }))}
                        onChange={index => applyConfig(configEntries[index])} />
                    </label>
                  )}
                </>
              )
            ) : (
              <>
                <label>
                  ID
                  <Input required value={id} disabled={working || Boolean(editor)}
                    maxLength={skillMode ? 64 : 24}
                    pattern={skillMode ? "[a-z0-9][a-z0-9_\\-]*" : "[a-z][a-z0-9_]*"}
                    onChange={e => setId(e.target.value)} />
                </label>
                {skillMode ? (
                  <>
                    <label>名称<Input required value={name} maxLength={80} onChange={e => setName(e.target.value)} /></label>
                    <label>适用说明<Input required value={description} maxLength={1024}
                      onChange={e => setDescription(e.target.value)} /></label>
                    <label>方法内容<Input.TextArea aria-label="方法内容" required rows={8} value={content}
                      onChange={e => setContent(e.target.value)} placeholder="使用 Markdown 描述步骤与完成检查" /></label>
                    <Checkbox checked={enabled} onChange={e => setEnabled(e.target.checked)}>启用 Skill</Checkbox>
                  </>
                ) : (
                  <>
                    <label>
                      连接方式
                      <Select aria-label="连接方式" value={server.transport ?? "stdio"} virtual={false}
                        getPopupContainer={element => element.closest("dialog") ?? element.parentElement!}
                        options={[
                          { label: "本地进程（stdio）", value: "stdio" },
                          { label: "Streamable HTTP", value: "http" },
                        ]}
                        onChange={transport => setServer({ ...server, transport })} />
                    </label>
                    {server.transport === "http" ? (
                      <>
                        <label>MCP URL<Input required type="url" value={server.url ?? ""}
                          onChange={e => setServer({ ...server, url: e.target.value })} placeholder="https://example.com/mcp" /></label>
                        <details>
                          <summary>HTTP 请求头</summary>
                          <label>请求头（JSON）<Input.TextArea aria-label="请求头（JSON）" rows={3} value={headers}
                            onChange={e => setHeaders(e.target.value)} spellCheck={false}
                            placeholder={'{"Authorization":"Bearer ${MCP_API_KEY}"}'} /></label>
                          <p>请求头支持引用后端环境变量，例如 <code>{"${MCP_API_KEY}"}</code>。</p>
                        </details>
                      </>
                    ) : (
                      <>
                        <label>启动命令<Input required value={server.command}
                          onChange={e => setServer({ ...server, command: e.target.value })} placeholder={"例如 ${PYTHON} 或 npx"} /></label>
                        <label>参数（每行一项）<Input.TextArea aria-label="参数（每行一项）" rows={3} value={args}
                          onChange={e => setArgs(e.target.value)} placeholder="examples/mcp_documents_server.py" /></label>
                        <details>
                          <summary>工作目录与环境变量</summary>
                          <label>工作目录<Input value={server.cwd} placeholder="."
                            onChange={e => setServer({ ...server, cwd: e.target.value })} /></label>
                          <label>固定环境变量（JSON）<Input.TextArea aria-label="固定环境变量（JSON）" rows={3} value={env}
                            onChange={e => setEnv(e.target.value)} spellCheck={false} /></label>
                          <label>继承环境变量名称（每行一个）<Input.TextArea aria-label="继承环境变量名称（每行一个）" rows={2} value={envFrom}
                            onChange={e => setEnvFrom(e.target.value)} /></label>
                        </details>
                      </>
                    )}
                    <label>操作超时（秒）<Input required type="number" min={1} max={120} step="any"
                      value={server.timeout_seconds}
                      onChange={e => setServer({ ...server, timeout_seconds: Number(e.target.value) })} /></label>
                    <Checkbox checked={server.enabled}
                      onChange={e => setServer({ ...server, enabled: e.target.checked })}>启用服务</Checkbox>
                  </>
                )}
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
              {editor === "" && addMode === "import" && !skillMode ? (
                <button key="read-config" type="button" className="primary-button" disabled={!configText.trim()} onClick={readConfig}>读取配置</button>
              ) : (
                <button key="save-config" type="submit" className="primary-button" disabled={working || (editor === "" && addMode === "import" && !skillFiles.length)}>
                  {working ? "保存中…" : skillMode && editor === "" && addMode === "import" ? "导入 Skill" : "保存配置"}
                </button>
              )}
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
