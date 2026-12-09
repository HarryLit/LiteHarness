import { useEffect, useLayoutEffect, useRef } from "react";

export function useConversationScroll(thread: string | null, content: unknown, enabled = true) {
  const enabledRef = useRef(enabled);
  enabledRef.current = enabled;
  const viewport = useRef<HTMLDivElement>(null);
  const body = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const scrollDirection = useRef(0);
  function resume(behavior: ScrollBehavior = "auto") {
    following.current = true;
    scrollDirection.current = 0;
    viewport.current?.scrollTo({
      top: viewport.current.scrollHeight,
      behavior,
    });
  }
  function pause() {
    following.current = false;
  }
  function onScroll() {
    if (!enabledRef.current) return;
    const element = viewport.current;
    if (!element) return;
    const nearBottom =
      element.scrollHeight - element.scrollTop - element.clientHeight < 65;
    if (!nearBottom) following.current = false;
    else if (scrollDirection.current > 0) following.current = true;
  }
  function onWheel(deltaY: number) {
    if (!enabledRef.current) return;
    scrollDirection.current = Math.sign(deltaY);
    if (deltaY < 0) pause();
  }
  useLayoutEffect(() => {
    if (enabled) resume();
  }, [thread, enabled]);
  useLayoutEffect(() => {
    if (enabled && following.current) resume();
  }, [content, enabled]);
  useLayoutEffect(() => {
    const observer = new ResizeObserver(() => {
      if (!enabledRef.current) return;
      if (following.current) resume();
    });
    if (body.current) observer.observe(body.current);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    const element = viewport.current;
    if (!element) return;
    const handleWheel = (event: WheelEvent) => onWheel(event.deltaY);
    element.addEventListener("scroll", onScroll, { passive: true });
    element.addEventListener("wheel", handleWheel, { passive: true });
    return () => {
      element.removeEventListener("scroll", onScroll);
      element.removeEventListener("wheel", handleWheel);
    };
  }, []);
  return { viewport, body, resume, pause };
}
