import { useEffect, useState } from "react";
import { AutoComplete, Checkbox, Input, InputNumber, Select, Switch } from "antd";
import { Plus } from "lucide-react";
import { api } from "../api";
import Modal from "./Modal";
import { embeddingPresets, type EmbeddingModelPreset } from "../embeddingPresets";

type Model = { model_id: string; name: string; thinking_levels: string[] };
type Provider = { id: string; name: string; base_url: string; auth_mode: string; builtin_provider: string;
  models: Model[]; key_configured: boolean; environment_key_configured: boolean; api_key_env?: string | null };
type Services = { bocha_enabled: boolean; bocha_key_configured: boolean; embedding_key_configured: boolean;
  embedding_environment_keys?: string[];
  embedding: { enabled: boolean; provider: string; model: string; base_url: string; dimensions: number | null; request_dimensions: boolean } };

function failureMessage(error: unknown) { return error instanceof Error ? error.message : "操作失败，请重试。"; }

export default function DesktopSettings() {
  const [providers, setProviders] = useState<Provider[]>([]);
  const [editing, setEditing] = useState<Provider | "new" | null>(null);
  const [removing, setRemoving] = useState<Provider | null>(null);
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [auth, setAuth] = useState("bearer");
  const [models, setModels] = useState("");
  const [key, setKey] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function load() { setProviders(await api<Provider[]>("/api/desktop/providers")); }
  useEffect(() => { void load().catch((failure: unknown) => setError(failureMessage(failure))); }, []);
  function edit(provider?: Provider) {
    setEditing(provider ?? "new"); setName(provider?.name ?? ""); setUrl(provider?.base_url ?? "");
    setAuth(provider?.auth_mode ?? "bearer"); setModels(provider?.models.map(item =>
      item.model_id + (item.thinking_levels.length ? ` | ${item.thinking_levels.join(", ")}` : "")).join("\n") ?? "");
    setKey(""); setError(""); setNotice("");
  }
  async function save() {
    if (!editing) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const provider = editing === "new" ? null : editing;
      const entries = models.split("\n").map(line => line.trim()).filter(Boolean).map(line => {
        const [model_id, ...levels] = line.split("|");
        return { model_id: model_id.trim(), thinking_levels: levels.join("|").split(",").map(level => level.trim()).filter(Boolean) };
      });
      const path = provider?.builtin_provider ? `/api/desktop/provider-presets/${provider.builtin_provider}/${provider.id}` :
        `/api/desktop/providers${provider ? `/${provider.id}` : ""}`;
      const credentials = { ...(key.trim() ? { api_key: key } : {}) };
      await api(path, { method: provider ? "PUT" : "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(provider?.builtin_provider ? credentials : { name, base_url: url, auth_mode: auth, models: entries, ...credentials }) });
      await load(); setEditing(null); setNotice("设置已保存，重启 Desktop 后生效。");
    } catch (failure) { setError(failureMessage(failure)); }
    finally { setBusy(false); }
  }
  async function remove() {
    if (!removing) return;
    setBusy(true); setError("");
    try { await api(`/api/desktop/providers/${removing.id}`, { method: "DELETE" }); await load(); setRemoving(null); setNotice("供应商已删除，重启 Desktop 后生效。"); }
    catch (failure) { setError(failureMessage(failure)); }
    finally { setBusy(false); }
  }
  async function clearProviderKey(provider: Provider) {
    setBusy(true); setError(""); setNotice("");
    try {
      const updated = await api<Provider>(`/api/desktop/providers/${encodeURIComponent(provider.id)}/key`, { method: "DELETE" });
      setProviders(items => items.map(item => item.id === updated.id ? updated : item));
      setEditing(updated); setNotice("已清除保存的密钥，重启 Desktop 后生效。");
    } catch (failure) { setError(failureMessage(failure)); }
    finally { setBusy(false); }
  }
  const current = editing && editing !== "new" ? editing : null;
  return <section className="settings-content desktop-settings">
    <div className="settings-intro"><h2>模型供应商</h2><p>内置供应商可直接选择；需要认证时可配置 API Key 或使用环境变量。</p></div>
    {notice && !editing && <p className="settings-notice" role="status">{notice}</p>}
    {error && !editing && !removing && <p className="settings-alert" role="alert">{error}</p>}
    <div className="settings-card desktop-provider-card">
      <div className="desktop-section-heading"><div><h3>聊天模型</h3><p>管理供应商和模型配置</p></div>
        <button className="secondary-button desktop-add-provider" onClick={() => edit()}><Plus size={15} />添加自定义供应商</button></div>
      <div className="desktop-provider-list">{providers.map(item => <div key={item.id} className="desktop-provider-row">
        <div><strong>{item.name}</strong><p>{item.builtin_provider ? "内置供应商" : "自定义供应商"} · {item.models.length} 个模型</p></div>
        <span className="desktop-provider-status">{item.auth_mode === "none" ? "无需密钥" : item.key_configured ? "已配置密钥" : item.environment_key_configured ? `使用环境变量 ${item.api_key_env ?? ""}` : item.api_key_env ? `未配置密钥，可设置 ${item.api_key_env}` : "未配置密钥"}</span>
        <button className="secondary-button" onClick={() => edit(item)}>配置</button>
        {!item.builtin_provider && <button className="secondary-button" onClick={() => { setError(""); setRemoving(item); }}>删除</button>}
      </div>)}</div>
    </div>
    {editing && <Modal title={current ? `配置 ${current.name}` : "添加自定义供应商"} onClose={() => !busy && setEditing(null)} className="desktop-provider-modal">
      <div className="desktop-form">
        {!current?.builtin_provider && <>
          <label>供应商名称<Input value={name} onChange={e => setName(e.target.value)} placeholder="例如：本地模型" /></label>
          <label>Base URL<Input value={url} onChange={e => setUrl(e.target.value)} placeholder="https://example.com/v1" /></label>
          <label>认证方式<Select aria-label="认证方式" value={auth} onChange={setAuth} options={[{ value: "bearer", label: "API Key" }, { value: "none", label: "无认证" }]} /></label>
          <label>模型 ID <small>每行一个，第一项为默认模型；可在 | 后填写思考档位</small><Input.TextArea rows={4} value={models} onChange={e => setModels(e.target.value)} placeholder={"model-a | low, medium, high\nmodel-b"} /></label>
        </>}
        {(current?.builtin_provider || auth === "bearer") && <label>API Key<Input value={key} onChange={e => setKey(e.target.value)} placeholder={current?.key_configured ? "已保存，留空保留" : "选填"} autoComplete="off" spellCheck={false} />
          {current?.api_key_env && <small>未保存密钥时，可使用环境变量 {current.api_key_env}。</small>}</label>}
        {current?.key_configured && <button type="button" className="desktop-clear-key" disabled={busy} onClick={() => void clearProviderKey(current)}>清除已保存的密钥</button>}
        {notice && <p className="settings-notice" role="status">{notice}</p>}
        {error && <p className="settings-alert" role="alert">{error}</p>}
        <div className="modal-actions"><button className="secondary-button" disabled={busy} onClick={() => setEditing(null)}>取消</button>
          <button className="primary-button" disabled={busy || (!current?.builtin_provider && (!name.trim() || !url.trim() || !models.trim()))} onClick={() => void save()}>{busy ? "保存中…" : "保存"}</button></div>
      </div>
    </Modal>}
    {removing && <Modal title="删除供应商" onClose={() => !busy && setRemoving(null)}><p>确定删除供应商「{removing.name}」及其保存的密钥吗？</p>
      {error && <p className="settings-alert" role="alert">{error}</p>}
      <div className="modal-actions"><button className="secondary-button" disabled={busy} onClick={() => setRemoving(null)}>取消</button><button className="primary-button" disabled={busy} onClick={() => void remove()}>确认删除</button></div>
    </Modal>}
  </section>;
}

export function DesktopServices({ kind }: { kind: "search" | "embedding" }) {
  const [services, setServices] = useState<Services | null>(null);
  const [key, setKey] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [modelSearch, setModelSearch] = useState("");
  useEffect(() => { let active = true; api<Services>("/api/desktop/services").then(value => { if (active) setServices({ ...value, embedding: { ...value.embedding, dimensions: value.embedding.dimensions ?? 1024 } }); }).catch(failure => { if (active) setError(failureMessage(failure)); }); return () => { active = false; }; }, [kind]);
  async function save() {
    if (!services) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const value = kind === "search" ? { enabled: services.bocha_enabled } : {
        ...services.embedding,
        request_dimensions: modelPreset ? !modelPreset.fixedDimensions : services.embedding.request_dimensions,
      };
      const result = await api<Services>(`/api/desktop/services/${kind}`, { method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...value, ...(key.trim() ? { api_key: key } : {}) }) });
      setServices(result); setKey(""); setNotice("设置已保存，重启 Desktop 后生效。");
    } catch (failure) { setError(failureMessage(failure)); }
    finally { setBusy(false); }
  }
  async function clearServiceKey() {
    setBusy(true); setError(""); setNotice("");
    try {
      const updated = await api<Services>(`/api/desktop/services/${kind}/key`, { method: "DELETE" });
      setServices(current => current && { ...current, bocha_key_configured: updated.bocha_key_configured, embedding_key_configured: updated.embedding_key_configured, embedding_environment_keys: updated.embedding_environment_keys });
      setNotice("已清除保存的密钥，重启 Desktop 后生效。");
    } catch (failure) { setError(failureMessage(failure)); }
    finally { setBusy(false); }
  }
  function updateEmbedding(value: Partial<Services["embedding"]>) { if (services) setServices({ ...services, embedding: { ...services.embedding, ...value } }); }
  const search = kind === "search";
  const configured = search ? services?.bocha_key_configured : services?.embedding_key_configured;
  const environmentKeys = services?.embedding_environment_keys ?? [];
  const providerEnvironmentKey = services?.embedding.provider === "openai" ? "OPENAI_API_KEY" : services?.embedding.provider === "dashscope" ? "DASHSCOPE_API_KEY" : "";
  const embeddingEnvironmentKey = environmentKeys.includes("EMBEDDING_API_KEY") ? "EMBEDDING_API_KEY" : environmentKeys.includes(providerEnvironmentKey) ? providerEnvironmentKey : "";
  const enabled = search ? services?.bocha_enabled : services?.embedding.enabled;
  const preset = services ? embeddingPresets[services.embedding.provider] : undefined;
  const modelPreset: EmbeddingModelPreset | undefined = preset?.models.find(item => item.id === services?.embedding.model);
  const dimensions = services?.embedding.dimensions;
  const invalidDimensions = dimensions == null || dimensions < 1 || dimensions > 8192 || !Number.isInteger(dimensions) || !!(modelPreset && (
    (modelPreset.fixedDimensions != null && dimensions !== modelPreset.fixedDimensions) ||
    (modelPreset.maxDimensions != null && dimensions > modelPreset.maxDimensions) ||
    (modelPreset.dimensions != null && !modelPreset.dimensions.includes(dimensions))
  ));
  function chooseModel(model: string) {
    const definition = preset?.models.find(item => item.id === model);
    updateEmbedding({ model, ...(definition?.fixedDimensions ? { dimensions: definition.fixedDimensions } : {}),
      ...(modelPreset?.fixedDimensions && definition && !definition.fixedDimensions ? { dimensions: 1024 } : {}),
      ...(definition ? { request_dimensions: !definition.fixedDimensions } : {}) });
  }
  return <section className="settings-content desktop-settings">
    <div className="settings-intro"><h2>{search ? "联网搜索" : "向量服务"}</h2><p>{search ? "配置智能体使用的联网搜索服务。" : "配置记忆与资料库使用的向量模型。"}</p></div>
    {error && <p className="settings-alert" role="alert">{error}</p>}{notice && <p className="settings-notice" role="status">{notice}</p>}
    {services && <div className="settings-card desktop-service-card">
      <div className="desktop-service-toggle"><div><h3>{search ? "博查搜索" : "向量服务"}</h3><p>{search ? "允许智能体通过博查搜索网络信息。" : "启用后，内容会发送至所选向量服务。"}</p></div>
        <Switch aria-label={search ? "启用博查搜索" : "启用向量服务"} checked={enabled} onChange={checked => {
          if (!checked) setKey("");
          if (search) setServices({ ...services, bocha_enabled: checked }); else updateEmbedding({ enabled: checked });
        }} /></div>
      {enabled && <div className="desktop-form desktop-service-fields">
        {!search && <>
          <p>更改模型或维度后需要重建索引。</p>
          <label>向量供应商<Select aria-label="向量供应商" value={services.embedding.provider || undefined} placeholder="请选择" onChange={(provider: string) => {
            const next = embeddingPresets[provider];
            updateEmbedding({ provider, model: next?.defaultModel ?? "", base_url: next?.baseUrl ?? "",
              dimensions: 1024, request_dimensions: provider === "openai" || provider === "dashscope" });
          }} options={[{ value: "openai", label: "OpenAI" }, { value: "dashscope", label: "DashScope" }, { value: "ollama", label: "Ollama" }, { value: "custom", label: "自定义兼容接口" }]} /></label>
          <label>模型 ID<AutoComplete aria-label="模型 ID" value={services.embedding.model} onChange={chooseModel}
            onFocus={() => setModelSearch("")} onSearch={setModelSearch}
            options={preset?.models.filter(item => item.id.toLowerCase().includes(modelSearch.toLowerCase())).map(item => ({ value: item.id })) ?? []}
            placeholder="选择或输入模型 ID" /></label>
          <label>Base URL<Input value={services.embedding.base_url} onChange={e => updateEmbedding({ base_url: e.target.value })} /></label>
          <label>向量维度<InputNumber aria-label="向量维度" min={1} max={8192} value={services.embedding.dimensions} onChange={value => updateEmbedding({ dimensions: value })} />
            {modelPreset?.fixedDimensions && <small>该模型只支持 {modelPreset.fixedDimensions} 维。</small>}
            {modelPreset?.dimensions && <small>支持的维度：{modelPreset.dimensions.join("、")}。</small>}
            {modelPreset?.maxDimensions && <small>支持 1–{modelPreset.maxDimensions} 维。</small>}
            {invalidDimensions && <small className="desktop-field-error" role="alert">当前维度不受该模型支持。</small>}</label>
          {!modelPreset && <Checkbox checked={services.embedding.request_dimensions} onChange={e => updateEmbedding({ request_dimensions: e.target.checked })}>向接口发送维度参数</Checkbox>}
        </>}
        <label>{search ? "博查 API Key" : "Embedding API Key"}<Input value={key} onChange={e => setKey(e.target.value)} placeholder={configured ? "已设置，留空表示不修改" : !search && embeddingEnvironmentKey ? `已使用环境变量：${embeddingEnvironmentKey}` : "未配置"} autoComplete="off" spellCheck={false} /></label>
        {!search && <p className="desktop-service-hint">未保存密钥时使用 EMBEDDING_API_KEY；OpenAI 和 DashScope 还可分别使用 OPENAI_API_KEY、DASHSCOPE_API_KEY 环境变量。设置修改后需重启 Desktop。</p>}
        {search && <p className="desktop-service-hint">登录博查开放平台，在 API KEY 管理中创建密钥。<a href="https://open.bochaai.com/api-keys" target="_blank" rel="noopener noreferrer">获取 API Key ↗</a></p>}
        {configured && <button type="button" className="desktop-clear-key" disabled={busy} onClick={() => void clearServiceKey()}>清除已保存的密钥</button>}
      </div>}
      <div className="desktop-service-actions"><button className="primary-button" disabled={busy || (!search && !!enabled && !!invalidDimensions)} onClick={() => void save()}>{busy ? "保存中…" : "保存设置"}</button></div>
    </div>}
  </section>;
}
