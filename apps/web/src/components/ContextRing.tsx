export default function ContextRing({ percent }: { percent: number | null }) {
  const progress = Math.min(100, Math.max(0, percent ?? 0));
  return <svg className="context-ring" viewBox="0 0 20 20" aria-hidden="true">
    <circle className="context-ring-track" cx="10" cy="10" r="7.5" />
    <circle className="context-ring-fill" cx="10" cy="10" r="7.5" pathLength="100"
      strokeDasharray={`${progress} 100`} transform="rotate(-90 10 10)" />
  </svg>;
}
