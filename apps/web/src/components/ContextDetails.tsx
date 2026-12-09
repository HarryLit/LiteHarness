import { useEffect, useRef, useState, type ReactNode } from "react";

export default function ContextDetails({ title, meta, children }: {
  title: string; meta?: string; children: ReactNode;
}) {
  const details = useRef<HTMLDetailsElement>(null);
  const animation = useRef<Animation | null>(null);
  const targetOpen = useRef(false);
  const [expanded, setExpanded] = useState(false);
  useEffect(() => () => { animation.current?.cancel(); }, []);

  function toggle() {
    const element = details.current;
    if (!element) return;
    const startHeight = element.getBoundingClientRect().height;
    animation.current?.cancel();
    const nextOpen = !targetOpen.current;
    targetOpen.current = nextOpen;
    setExpanded(nextOpen);

    // Measure each natural endpoint, keeping content mounted throughout closing.
    element.open = nextOpen;
    const endHeight = element.getBoundingClientRect().height;
    element.open = true;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      element.open = nextOpen;
      animation.current = null;
      return;
    }
    const transition = element.animate(
      { height: [`${startHeight}px`, `${endHeight}px`] },
      { duration: 240, easing: "cubic-bezier(.2, 0, 0, 1)" },
    );
    animation.current = transition;
    transition.onfinish = () => {
      element.open = nextOpen;
      animation.current = null;
    };
  }

  return <details ref={details} className="context-details" data-expanded={expanded}>
    <summary aria-expanded={expanded} onClick={(event) => { event.preventDefault(); toggle(); }}>
      <svg className="context-details-icon" viewBox="0 0 20 20" aria-hidden="true">
        <path d="M6.5 10h7" />
        <path className="context-details-icon-vertical" d="M10 6.5v7" />
      </svg>{title}{meta && <span>{meta}</span>}
    </summary>
    <div className="context-details-content">{children}</div>
  </details>;
}
