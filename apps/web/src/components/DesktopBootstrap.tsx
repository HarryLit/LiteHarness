import { useEffect, useState } from "react";
import { Select } from "antd";
import App from "../App";
import { api } from "../api";

type Core = { invoke: (command: string, args: Record<string, unknown>) => Promise<unknown> };

export default function DesktopBootstrap() {
  const [configured, setConfigured] = useState<boolean | null>(null);
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [models, setModels] = useState("");
  const [key, setKey] = useState("");
  const [auth, setAuth] = useState("bearer");
  const [preset, setPreset] = useState("deepseek");
  const [presets, setPresets] = useState<Array<{id: string; name: string}>>([]);
  const [providerId, setProviderId] = useState("");
  const [savedLevels, setSavedLevels] = useState<Record<string, string[]>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    void api<Array<{id: string; name: string}>>("/api/desktop/provider-presets").then((items) => { if (active) setPresets(items); }).catch((failure: Error) => { if (active) setError(failure.message); });
    api<{configured: boolean}>("/api/desktop/status").then(async (result) => {
      if (!result.configured) {
        const providers = await api<Array<{id: string; name: string; base_url: string; auth_mode: string; builtin_provider: string; models: Array<{model_id: string; thinking_levels: string[]}>}>>("/api/desktop/providers");
        if (active && providers[0]) {
          const first = providers[0];
          setPreset(first.builtin_provider || "custom");
          setProviderId(first.id); setName(first.name); setUrl(first.base_url); setAuth(first.auth_mode);
          setModels(first.models.map((model) => model.model_id).join("\n"));
          setSavedLevels(Object.fromEntries(first.models.map((model) => [model.model_id, model.thinking_levels])));
        }
      }
      if (active) setConfigured(result.configured);
    }).catch((failure: Error) => { if (active) setError(failure.message); });
    return () => { active = false; };
  }, []);

  async function save() {
    setBusy(true); setError("");
    try {
      const path = preset === "custom" ? "/api/desktop/providers" : `/api/desktop/provider-presets/${preset}`;
      await api(`${path}${providerId ? `/${providerId}` : ""}`, { method: providerId ? "PUT" : "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(preset === "custom" ? { name, base_url: url, auth_mode: auth,
          models: models.split("\n").map((model_id) => model_id.trim()).filter(Boolean).map((model_id) => ({ model_id, thinking_levels: savedLevels[model_id] ?? [] })),
          ...(key.trim() ? { api_key: key } : {}) } : { ...(key.trim() ? { api_key: key } : {}) }) });
      const core = (window as unknown as { __TAURI__: { core: Core } }).__TAURI__.core;
      await core.invoke("desktop_restart", {});
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "配置保存失败。");
      setBusy(false);
    }
  }

  if (configured) return <App />;
  if (configured === null) {
    if (error) return <main className="desktop-setup"><p role="alert">{error}</p></main>;
    return <main className="desktop-loading" role="status" aria-label="正在启动 Desktop">
      <span className="desktop-loading-announcement">正在启动 Desktop…</span>
      <div className="desktop-loading-layout" aria-hidden="true">
        <aside className="desktop-loading-sidebar">
          <div className="desktop-loading-brand"><span className="brand-mark" /><strong>LiteHarness</strong></div>
          <div className="desktop-loading-sidebar-content">
            <div className="desktop-loading-bar desktop-loading-new" />
            <div className="desktop-loading-bar desktop-loading-section" />
            <div className="desktop-loading-bar desktop-loading-item" />
            <div className="desktop-loading-bar desktop-loading-section" />
            <div className="desktop-loading-bar desktop-loading-item" />
            <div className="desktop-loading-bar desktop-loading-item short" />
            <div className="desktop-loading-bar desktop-loading-item" />
            <div className="desktop-loading-sidebar-footer desktop-loading-bar" />
          </div>
        </aside>
        <div className="desktop-loading-main">
          <div className="desktop-loading-header"><div className="desktop-loading-bar" /></div>
          <div className="desktop-loading-welcome"><div className="desktop-loading-bar title" /><div className="desktop-loading-bar subtitle" /></div>
          <div className="desktop-loading-composer"><div className="desktop-loading-composer-box"><div className="desktop-loading-bar placeholder" /><div className="desktop-loading-bar send" /></div><div className="desktop-loading-composer-footer"><div className="desktop-loading-bar" /><div className="desktop-loading-bar" /></div></div>
        </div>
      </div>
    </main>;
  }
  return <main className="desktop-setup"><section className="desktop-setup-card">
    <h1>配置模型服务</h1>
    <p>选择模型服务。Desktop 默认使用工作空间权限，可在对话中切换权限。</p>
    <label>供应商<Select aria-label="供应商" value={preset} onChange={(value: string) => { setPreset(value); setKey(""); }}
      options={[...presets.map((item) => ({ value: item.id, label: item.name })), { value: "custom", label: "自定义服务" }]} /></label>
    {preset === "custom" && <>
    <label>供应商名称<input value={name} onChange={(event) => setName(event.target.value)} /></label>
    <label>Base URL<input value={url} onChange={(event) => setUrl(event.target.value)} placeholder="https://example.com/v1" /></label>
    <label>模型 ID（每行一个，第一项为默认模型）<textarea value={models} onChange={(event) => setModels(event.target.value)} /></label>
    <label>认证方式<Select aria-label="认证方式" value={auth} onChange={setAuth} options={[{ value: "bearer", label: "API Key" }, { value: "none", label: "无认证" }]} /></label>
    </>}
    {(preset !== "custom" || auth === "bearer") && <label>API Key（选填）<input type="password" value={key} onChange={(event) => setKey(event.target.value)} />
      {preset !== "custom" && <span>留空时使用对应供应商的环境变量；未配置密钥时可先保存，使用模型前需要完成认证。</span>}</label>}
    {error && <p role="alert">{error}</p>}
    <button disabled={busy || (preset === "custom" && (!name.trim() || !url.trim() || !models.trim()))} onClick={() => void save()}>
      {busy ? "正在保存…" : "保存并重启"}
    </button>
  </section></main>;
}
