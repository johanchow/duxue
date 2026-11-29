import { useState } from 'react';

// Teach in the supplied order. Recognize only fully specified rows; one
// unsupported primitive makes the entire scene use its reviewed alternative.
type Row =
  | { type: 'text'; content: string; position?: string }
  | {
      type: 'rect' | 'line';
      label: string;
      count: number;
      arrangement: 'horizontal';
    };
function valid(row: Row) {
  if (!row || typeof row !== 'object') return false;
  if (row.type === 'text')
    return (
      typeof row.content === 'string' &&
      Object.keys(row).every((k) => ['type', 'content', 'position'].includes(k))
    );
  return (
    ['rect', 'line'].includes(row.type) &&
    typeof row.label === 'string' &&
    Number.isInteger(row.count) &&
    row.count >= 1 &&
    row.count <= 100 &&
    row.arrangement === 'horizontal' &&
    Object.keys(row).every((k) =>
      ['type', 'label', 'count', 'arrangement'].includes(k),
    )
  );
}
export function CountDiagram({
  elements,
  fallback,
}: {
  elements: Row[];
  fallback: React.ReactNode;
}) {
  const [count, setCount] = useState(1);
  if (
    !Array.isArray(elements) ||
    !elements.length ||
    elements.length > 40 ||
    !elements.every(valid)
  )
    return fallback;
  return (
    <figure className="count-diagram">
      {elements.map((row, i) => (
        <section className={i < count ? 'revealed' : 'unrevealed'} key={i}>
          {row.type === 'text' ? (
            <p>{row.content}</p>
          ) : (
            <>
              <small>
                {row.label} × {row.count}
              </small>
              <div
                className="counters"
                role="img"
                aria-label={row.count + ' 个' + row.label}
              >
                {Array.from({ length: row.count }, (_, n) => (
                  <i className={row.type} key={n} />
                ))}
              </div>
            </>
          )}
        </section>
      ))}
      <div className="tools">
        <button disabled={count === 1} onClick={() => setCount(count - 1)}>
          上一步演示
        </button>
        <span>
          {count} / {elements.length}
        </span>
        <button
          disabled={count === elements.length}
          onClick={() => setCount(count + 1)}
        >
          展开下一步
        </button>
      </div>
    </figure>
  );
}
