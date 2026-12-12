import type { EfficiencyPoint, HistoryPoint, RecoveryBar } from "@/lib/types";

export function RecoveryChart({ bars }: { bars: RecoveryBar[] }) {
  return (
    <div>
      {bars.map((bar) => (
        <div key={bar.label} className="bar-row">
          <span>{bar.label}</span>
          <div className="bar-track" role="img" aria-label={`${bar.label}: ${bar.recovered} of ${bar.total} recovered`}>
            <div className="bar-fill" style={{ width: `${(bar.recovered / bar.total) * 100}%` }} />
          </div>
          <span className="meta">
            {bar.recovered}/{bar.total}
          </span>
        </div>
      ))}
    </div>
  );
}

export function HistoryChart({ points, label }: { points: HistoryPoint[]; label?: string }) {
  const width = 960;
  const height = 185;
  const padLeft = 42;
  const padRight = 28;
  const padY = 24;
  const innerWidth = width - padLeft - padRight;
  const innerHeight = height - padY * 2;
  const coords = points.map((point, index) => {
    const x =
      points.length === 1
        ? padLeft + innerWidth / 2
        : padLeft + (index * innerWidth) / (points.length - 1);
    const y = height - padY - point.completion * innerHeight;
    return { ...point, x, y };
  });
  const d = coords.map((point, index) => `${index === 0 ? "M" : "L"}${point.x},${point.y}`).join(" ");

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label={label ?? "Completion rate for finished evaluation suites"}
    >
      {[0, 0.25, 0.5, 0.75, 1].map((tick) => {
        const y = height - padY - tick * innerHeight;
        return (
          <g key={tick}>
            <line x1={padLeft} x2={width - padRight} y1={y} y2={y} stroke="var(--border-subtle)" strokeWidth="1" />
            <text
              x={padLeft - 6}
              y={y + 3}
              textAnchor="end"
              fill="var(--text-muted)"
              fontSize="10"
              fontFamily="var(--font-mono)"
            >
              {Math.round(tick * 100)}%
            </text>
          </g>
        );
      })}
      {coords.length > 1 ? <path d={d} fill="none" stroke="var(--signal)" strokeWidth="2" /> : null}
      {coords.map((point) => (
        <g key={point.label}>
          <circle cx={point.x} cy={point.y} r="3.75" fill="var(--signal)">
            <title>{`${point.label}: ${Math.round(point.completion * 100)}% completion`}</title>
          </circle>
          {coords.length === 1 ? (
            <text
              x={point.x}
              y={point.y - 8}
              textAnchor="middle"
              fill="var(--signal)"
              fontSize="10"
              fontFamily="var(--font-mono)"
            >
              {Math.round(point.completion * 100)}%
            </text>
          ) : null}
          <text
            x={point.x}
            y={height - 3}
            textAnchor="middle"
            fill="var(--text-muted)"
            fontSize="10"
            fontFamily="var(--font-mono)"
          >
            {point.label}
          </text>
        </g>
      ))}
    </svg>
  );
}

export function EfficiencyChart({ points }: { points: EfficiencyPoint[] }) {
  if (points.length === 0) {
    return <p className="meta" style={{ marginTop: 10 }}>No completed runs in this scope yet.</p>;
  }

  const width = 340;
  const height = 165;
  const padLeft = 34;
  const padRight = 14;
  const padTop = 12;
  const padBottom = 26;
  const maxCalls = Math.max(20, ...points.map((point) => Math.ceil((point.toolCalls + 2) / 5) * 5));
  const innerWidth = width - padLeft - padRight;
  const innerHeight = height - padTop - padBottom;
  const xOf = (calls: number) => padLeft + (Math.min(calls, maxCalls) / maxCalls) * innerWidth;
  const yOf = (value: number) => height - padBottom - value * innerHeight;

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label="Citation precision and evidence coverage against tool calls"
    >
      {[0, 0.5, 1].map((tick) => {
        const y = yOf(tick);
        return (
          <g key={tick}>
            <line x1={padLeft} x2={width - padRight} y1={y} y2={y} stroke="var(--border-subtle)" strokeWidth="1" />
            <text
              x={padLeft - 6}
              y={y + 3}
              textAnchor="end"
              fill="var(--text-muted)"
              fontSize="9"
              fontFamily="var(--font-mono)"
            >
              {Math.round(tick * 100)}%
            </text>
          </g>
        );
      })}
      <line x1={padLeft} y1={height - padBottom} x2={width - padRight} y2={height - padBottom} stroke="var(--border-default)" />
      <line x1={padLeft} y1={padTop} x2={padLeft} y2={height - padBottom} stroke="var(--border-default)" />
      {points.map((point) => {
        const title = point.label ?? point.id;
        const precisionPct = Math.round(point.citationPrecision * 100);
        const coveragePct = Math.round(point.coverage * 100);
        return (
          <g key={point.id}>
            <circle cx={xOf(point.toolCalls)} cy={yOf(point.citationPrecision)} r="3.75" fill="var(--signal)">
              <title>{`${title} — ${point.toolCalls} tool calls · Citation precision ${precisionPct}%`}</title>
            </circle>
            <circle
              cx={xOf(point.toolCalls)}
              cy={yOf(point.coverage)}
              r="3.25"
              fill="none"
              stroke="var(--status-info)"
              strokeWidth="1.5"
            >
              <title>{`${title} — ${point.toolCalls} tool calls · Evidence coverage ${coveragePct}%`}</title>
            </circle>
          </g>
        );
      })}
      <text x={padLeft} y={height - 6} textAnchor="start" fill="var(--text-muted)" fontSize="9" fontFamily="var(--font-mono)">
        0
      </text>
      <text x={padLeft + innerWidth / 2} y={height - 6} textAnchor="middle" fill="var(--text-muted)" fontSize="10">
        Tool calls
      </text>
      <text x={width - padRight} y={height - 6} textAnchor="end" fill="var(--text-muted)" fontSize="9" fontFamily="var(--font-mono)">
        {maxCalls}
      </text>
    </svg>
  );
}
