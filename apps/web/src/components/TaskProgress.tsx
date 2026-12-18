import { Check, ChevronDown, Circle, CircleX, LoaderCircle } from "lucide-react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { RunTiming } from "../api";

export default function TaskProgress({ run }: { run?: RunTiming }) {
  const [expanded, setExpanded] = useState(false);
  const [closing, setClosing] = useState(false);
  const [closingExpanded, setClosingExpanded] = useState(false);
  const content = useRef<HTMLDivElement>(null);
  const [height, setHeight] = useState<number>();
  const allDone = Boolean(run?.plan?.length && run.plan.every((step) => step.status === "done"));
  const wasDone = useRef(allDone);
  function closeProgress() {
    setClosingExpanded(expanded);
    setClosing(true);
    setExpanded(false);
  }
  function toggleProgress() {
    if (expanded) closeProgress();
    else { setClosing(false); setExpanded(true); }
  }
  useEffect(() => {
    if (allDone && !wasDone.current) closeProgress();
    wasDone.current = allDone;
  }, [allDone]);
  useEffect(() => {
    if (!closing) return;
    const timer = window.setTimeout(() => setClosing(false), 400);
    return () => window.clearTimeout(timer);
  }, [closing]);
  useLayoutEffect(() => {
    const element = content.current;
    if (!element) return;
    const update = () => {
      if (!closing) { setHeight(element.offsetHeight); return; }
      if (allDone) { setHeight(24); return; }
      const heading = element.querySelector<HTMLElement>(".task-progress-heading");
      const current = element.querySelector<HTMLElement>(".task-progress-current");
      setHeight((heading?.offsetHeight ?? 0) + (current?.offsetHeight ?? 0));
    };
    update();
    const observer = new ResizeObserver(update);
    observer.observe(element);
    return () => observer.disconnect();
  }, [Boolean(run?.plan?.length), closing, allDone]);
  if (!run?.plan?.length) return null;
  const labels = { pending: "待处理", running: "进行中", done: "已完成", failed: "未完成" };
  const completed = run.plan.filter((step) => step.status === "done").length;
  const current = run.plan.find((step) => step.status === "running")
    ?? [...run.plan].reverse().find((step) => step.status !== "pending")
    ?? run.plan[0];
  const CurrentIcon = current.status === "done" ? Check : current.status === "running" ? LoaderCircle : current.status === "failed" ? CircleX : Circle;
  const compact = allDone && !expanded && !closing;
  const showExpanded = expanded || (closing && closingExpanded);
  return <section className={`task-progress${compact ? " task-progress-compact" : ""}${allDone && closing ? " task-progress-fading" : ""}`} style={{ height }} aria-label="任务进度"
    onTransitionEnd={(event) => { if (event.target === event.currentTarget && event.propertyName === "height") setClosing(false); }}>
    <div className="task-progress-inner" ref={content}>
    <button type="button" className={`task-progress-summary${showExpanded ? " showing-expanded" : ""}`} aria-expanded={expanded} aria-label="任务进度详情" onClick={toggleProgress}>
    <span className="task-progress-heading"><strong>任务进度</strong><span>{completed} / {run.plan.length} 已完成</span></span>
    <div className={`task-progress-current task-step ${current.status}`}>
      <CurrentIcon size={15} className={current.status === "running" ? "spin" : undefined} aria-hidden="true" />
      <span>{current.title}</span><small>{labels[current.status]}</small>
    </div>
    </button>
    <div className={`task-progress-panel${showExpanded ? " expanded" : ""}`} inert={!expanded}>
    <div><ol>{run.plan.map((step) => {
      const Icon = step.status === "done" ? Check : step.status === "running" ? LoaderCircle : step.status === "failed" ? CircleX : Circle;
      return <li key={step.id} className={`task-step ${step.status}`}>
        <Icon size={15} className={step.status === "running" ? "spin" : undefined} aria-hidden="true" />
        <div><span>{step.title}</span>{step.note && <p>{step.note}</p>}</div>
        {!allDone && <small>{labels[step.status]}</small>}
      </li>;
    })}</ol></div></div>
    </div>
    <button type="button" className="task-progress-icon-button" aria-expanded={expanded} aria-label={expanded ? "收起任务进度" : "展开任务进度"} onClick={toggleProgress}>
      <ChevronDown className="task-progress-compact-icon" size={18} aria-hidden="true" />
    </button>
  </section>;
}
