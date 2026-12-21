import { useState } from "react";
import { Select } from "antd";
import { ChevronDown } from "lucide-react";
import { supportsThinking } from "../api";
import type { ModelCatalog, ModelChoice, ModelOption } from "../api";
import Modal from "./Modal";
import DiscreteSlider from "./DiscreteSlider";

export function thinkingLabel(level: string, model?: ModelOption, showDefault = true) {
  if (level === "auto") level = model?.thinking_default ?? "auto";
  if (level === "auto") return "无推理设置";
  if (level.startsWith("budget:")) return `${Number(level.slice(7))} Token`;
  const label = level.toUpperCase();
  return showDefault && level === model?.thinking_default ? `${label} (默认)` : label;
}

export default function ModelPicker({
  catalog,
  selection,
  busy,
  onApply,
  onClose,
}: {
  catalog: ModelCatalog;
  selection: ModelChoice;
  busy: boolean;
  onApply: (choice: ModelChoice) => void;
  onClose: () => void;
}) {
  const [choice, setChoice] = useState(() => {
    const model = catalog.providers.find(item => item.id === selection.provider)?.models.find(item => item.id === selection.model);
    return {...selection, thinking: selection.thinking === "auto" ? model?.thinking_default ?? "auto" : selection.thinking};
  });
  const [choosingModel, setChoosingModel] = useState(false);
  const provider = catalog.providers.find(
    (item) => item.id === choice.provider,
  )!;
  const model = provider.models.find((item) => item.id === choice.model)!;
  const budget = model.thinking_budget;
  const editingBudget = choice.thinking.startsWith("budget:");
  const thinkingTitle = model.thinking_title ?? "思考强度";
  const explicitLevels = model.thinking.filter(level => level !== "auto");
  // For custom providers, auto means omitting the reasoning parameter and is a
  // distinct choice. Built-in defaults already name an explicit level.
  const levels = import.meta.env.MODE === "desktop" && model.thinking_default === "auto" && explicitLevels.length
    ? ["auto", ...explicitLevels]
    : explicitLevels;
  const supportsOptions = levels.length > 1 || Boolean(budget);
  const currentLevel = levels.includes(choice.thinking) ? choice.thinking : model.thinking_default;
  return (
    <Modal title="选择模型" onClose={onClose}>
      <div className="model-picker">
        <div className="picker-field">
          模型
          <button
            type="button"
            className="picker-current-model"
            aria-expanded={choosingModel}
            aria-controls="model-options"
            onClick={() => setChoosingModel((open) => !open)}
          >
            <span>
              <strong>{model.name}</strong>
              <small>
                {provider.name} · {model.id}
              </small>
            </span>
            <ChevronDown size={16} aria-hidden="true" />
          </button>
        </div>
        <div
          id="model-options"
          className={`model-options ${choosingModel ? "expanded" : ""}`}
          aria-hidden={!choosingModel}
          inert={!choosingModel}
        >
          <div className="model-options-content">
            <label className="picker-field">
              提供商
              <Select
                aria-label="提供商"
                value={choice.provider}
                onChange={(value) => {
                  const next = catalog.providers.find(
                    (item) => item.id === value,
                  )!;
                  const nextModel =
                    next.models.find(
                      (item) => item.id === next.default_model,
                    ) ?? next.models[0];
                  setChoice({
                    provider: next.id,
                    model: nextModel.id,
                    thinking: nextModel.thinking_default,
                  });
                }}
                options={catalog.providers.map((item) => ({
                  value: item.id,
                  label: `${item.name}${item.available ? "" : " · 未配置密钥"}`,
                }))}
                getPopupContainer={(node) =>
                  node.closest("dialog") ?? node.parentElement!
                }
                popupRender={(menu) => (
                  <div
                    ref={(element) =>
                      element
                        ?.querySelector('[role="listbox"]')
                        ?.setAttribute("aria-label", "提供商选项")
                    }
                  >
                    {menu}
                  </div>
                )}
              />
            </label>
            <fieldset className="picker-models">
              <legend className="sr-only">模型</legend>
              {provider.models
                .map((item) => (
                  <label
                    key={item.id}
                    className={`picker-model ${item.id === model.id ? "selected" : ""}`}
                  >
                    <input
                      type="radio"
                      name="model"
                      value={item.id}
                      checked={choice.model === item.id}
                      onChange={() =>
                        setChoice({
                          ...choice,
                          model: item.id,
                          thinking: item.thinking_default,
                        })
                      }
                    />
                    <span>
                      <strong>{item.name}</strong>
                      <small>{item.id}</small>
                    </span>
                    <span className="modality-badge">
                      {item.vision === true
                        ? "文字 · 图片"
                        : item.vision === false
                          ? "文字"
                          : "当前配置"}
                    </span>
                  </label>
                ))}
            </fieldset>
          </div>
        </div>
        <div className="picker-field">
          <div className="thinking-heading">
            <span>{thinkingTitle}</span>
            <span className="thinking-current">
              {editingBudget
                ? `预算 ${choice.thinking.slice(7) || budget?.min}`
                : thinkingLabel(choice.thinking, model)}
            </span>
          </div>
          {levels.length > 0 && <DiscreteSlider
            key={`${choice.provider}/${choice.model}`}
            label={thinkingTitle}
            options={levels.map(level => ({value:level, label:thinkingLabel(level, model)}))}
            disabled={!supportsOptions || editingBudget}
            value={currentLevel}
            onChange={(thinking) =>
              setChoice({ ...choice, thinking })
            }
          />}
        </div>
        {budget && (
          <div className="picker-field thinking-budget">
            <span>思考预算</span>
            {editingBudget ? (
              <div className="thinking-budget-row">
                <input
                  className="picker-budget"
                  type="number"
                  aria-label="思考过程的最大 Token 数"
                  min={budget.min}
                  max={budget.max}
                  step={1}
                  value={choice.thinking.slice(7)}
                  onChange={(event) =>
                    setChoice({
                      ...choice,
                      thinking: `budget:${event.target.value}`,
                    })
                  }
                  placeholder={
                    budget.max === undefined
                      ? `至少 ${budget.min}`
                      : `${budget.min}–${budget.max}`
                  }
                />
                <button
                  type="button"
                  className="thinking-budget-toggle"
                  onClick={() =>
                    setChoice({ ...choice, thinking: currentLevel })
                  }
                >
                  使用档位
                </button>
              </div>
            ) : (
              <button
                type="button"
                className="thinking-budget-toggle"
                onClick={() => setChoice({ ...choice, thinking: `budget:${budget.min}` })}
              >
                改为自定义 Token 数
              </button>
            )}
          </div>
        )}
        <p className="picker-note">
          {!supportsOptions && "该模型不提供推理设置。"}
          {busy
            ? "当前任务继续使用原设置，修改从下一条消息生效。"
            : "设置用于当前会话的下一条消息。"}
          {model.thinking_source && (
            <>
              {" "}
              <a href={model.thinking_source} target="_blank" rel="noreferrer">
                官方文档
              </a>
            </>
          )}
        </p>
        {!provider.available && (
          <p className="picker-warning" role="status">
            请在后端配置 {provider.key_env} 后重启服务。
          </p>
        )}
        <div className="modal-actions">
          <button type="button" className="secondary-button" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="primary-button"
            disabled={
              !provider.available || !(supportsThinking(model, choice.thinking) ||
                (import.meta.env.MODE === "desktop" && choice.thinking === "auto"))
            }
            onClick={() => {
              onApply(choice);
              onClose();
            }}
          >
            应用
          </button>
        </div>
      </div>
    </Modal>
  );
}
