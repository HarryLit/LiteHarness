import { useEffect, useRef, useState } from "react";
import type { CSSProperties, PointerEvent } from "react";

/** 连续跟手，松开后吸附到最近档位；原生 range 保留键盘和辅助技术支持。 */
export default function DiscreteSlider({label, options, value, disabled = false, onChange}: {
  label: string;
  options: {value: string; label: string}[];
  value: string;
  disabled?: boolean;
  onChange: (value: string) => void;
}) {
  const index = Math.max(0, options.findIndex(option => option.value === value));
  const maximum = Math.max(0, options.length - 1);
  const [position, setPosition] = useState<number | null>(null);
  const dragging = useRef(false);
  const pending = useRef<number | null>(null);
  const thumb = useRef<HTMLDivElement>(null);
  const [hoveredThumb, setHoveredThumb] = useState(false);
  const [hoveredStop, setHoveredStop] = useState<number | null>(null);
  const [clickFeedback, setClickFeedback] = useState(0);
  useEffect(() => {
    if (!clickFeedback) return;
    const timer = window.setTimeout(() => setClickFeedback(0), 420);
    return () => window.clearTimeout(timer);
  }, [clickFeedback]);
  const inactive = disabled || !maximum;
  const current = position ?? index;
  function isOverThumb(event: PointerEvent<HTMLInputElement>) {
    const knob = thumb.current?.getBoundingClientRect();
    return !!knob && Math.hypot(event.clientX - knob.x - knob.width / 2,
      event.clientY - knob.y - knob.height / 2) <= knob.width / 2;
  }
  function hover(event: PointerEvent<HTMLInputElement>) {
    if (inactive || event.pointerType === "touch") return;
    const bounds = event.currentTarget.getBoundingClientRect();
    const overThumb = isOverThumb(event);
    setHoveredThumb(overThumb);
    const nearest = Math.round(Math.max(0, Math.min(1,
      (event.clientX - bounds.left - 15) / Math.max(1, bounds.width - 30))) * maximum);
    const dotX = bounds.left + 15 + (maximum ? nearest / maximum : 0) * (bounds.width - 30);
    setHoveredStop(!overThumb && Math.hypot(event.clientX - dotX,
      event.clientY - bounds.y - bounds.height / 2) <= (hoveredStop === nearest ? 7 : 5) ? nearest : null);
  }
  function move(event: PointerEvent<HTMLInputElement>) {
    const bounds = event.currentTarget.getBoundingClientRect();
    const fraction = Math.max(0, Math.min(1, (event.clientX - bounds.left - 15) / Math.max(1, bounds.width - 30)));
    const next = fraction * maximum;
    pending.current = next;
    setPosition(next);
    const nearest = options[Math.round(next)].value;
    if (nearest !== value) onChange(nearest);
  }
  function finish() {
    dragging.current = false;
    const next = pending.current;
    pending.current = null;
    setPosition(null);
    if (!inactive && next !== null) onChange(options[Math.round(next)].value);
  }
  return <div className={`discrete-slider${position !== null ? " dragging" : ""}${(hoveredThumb || clickFeedback) && !inactive ? " thumb-hovered" : ""}${inactive ? " disabled" : ""}`}
    style={{"--slider-position": maximum ? current / maximum : 0} as CSSProperties}>
    <div className="discrete-slider-track" aria-hidden="true">
      <div className="discrete-slider-fill"/>
      {options.map((option, step) => <span key={option.value} className={`discrete-slider-stop${hoveredStop === step && !inactive ? " hovered" : ""}`}
        style={{"--stop-position": maximum ? step / maximum : 0} as CSSProperties}/>)}
    </div>
    <div ref={thumb} className="discrete-slider-thumb" aria-hidden="true"/>
    <input type="range" aria-label={label} aria-valuetext={options[index]?.label ?? ""}
      min={0} max={maximum} step="any" value={current} disabled={inactive}
      onPointerDown={event => {
        event.preventDefault();
        event.currentTarget.focus({preventScroll:true});
        if (!isOverThumb(event)) {
          setClickFeedback(previous => previous + 1);
          const bounds = event.currentTarget.getBoundingClientRect();
          const fraction = Math.max(0, Math.min(1, (event.clientX - bounds.left - 15) / Math.max(1, bounds.width - 30)));
          onChange(options[Math.round(fraction * maximum)].value);
          return;
        }
        dragging.current = true;
        event.currentTarget.setPointerCapture(event.pointerId);
        move(event);
      }}
      onPointerEnter={hover}
      onPointerLeave={() => { setHoveredThumb(false); setHoveredStop(null); }}
      onPointerMove={event => { hover(event); if (dragging.current) move(event); }}
      onPointerUp={event => { if (dragging.current) { move(event); finish(); } }}
      onPointerCancel={finish} onLostPointerCapture={finish} onBlur={finish}
      onChange={event => {
        const next = Number(event.target.value);
        if (dragging.current) {
          pending.current = next;
          setPosition(next);
          const nearest = options[Math.round(next)].value;
          if (nearest !== value) onChange(nearest);
        } else onChange(options[Math.round(next)].value);
      }}
      onKeyDown={event => {
        const directions: Record<string, number> = {ArrowLeft:-1, ArrowDown:-1, ArrowRight:1, ArrowUp:1, PageDown:-1, PageUp:1};
        if (event.key !== "Home" && event.key !== "End" && !(event.key in directions)) return;
        event.preventDefault();
        const next = event.key === "Home" ? 0 : event.key === "End" ? maximum : Math.min(maximum, Math.max(0, index + directions[event.key]));
        onChange(options[next].value);
      }}/>
  </div>;
}
