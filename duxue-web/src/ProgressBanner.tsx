export function ProgressBanner({
  current,
  recent = [],
}: {
  current: string;
  recent?: string[];
}) {
  if (!current) return null;
  const history = recent.filter((item) => item && item !== current).slice(-2);
  return (
    <div className="agent-progress" role="status" aria-live="polite">
      <div className="agent-progress-list">
        {history.map((text, idx) => (
          <div key={idx + '-' + text} className="agent-progress-item done">
            <span className="agent-progress-dot" aria-hidden="true">
              ·
            </span>
            <span>{text}</span>
          </div>
        ))}
        <div className="agent-progress-item active">
          <span className="agent-progress-dot" aria-hidden="true" />
          <span>{current}</span>
        </div>
      </div>
    </div>
  );
}
