import { Check, Circle, CircleX, LoaderCircle } from "lucide-react";
import type { RunTiming } from "../api";

export default function TaskProgress({ run }: { run?: RunTiming }) {
  if (!run?.plan?.length) return null;
  const labels = { pending: "待处理", running: "进行中", done: "已完成", failed: "未完成" };
  const completed = run.plan.filter((step) => step.status === "done").length;
  return <section className="task-progress" aria-label="任务进度">
    <div className="task-progress-heading"><strong>任务进度</strong><span>{completed} / {run.plan.length} 已完成</span></div>
    <ol>{run.plan.map((step) => {
      const Icon = step.status === "done" ? Check : step.status === "running" ? LoaderCircle : step.status === "failed" ? CircleX : Circle;
      return <li key={step.id} className={`task-step ${step.status}`}>
        <Icon size={15} className={step.status === "running" ? "spin" : undefined} aria-hidden="true" />
        <div><span>{step.title}</span>{step.note && <p>{step.note}</p>}</div>
        <small>{labels[step.status]}</small>
      </li>;
    })}</ol>
  </section>;
}
