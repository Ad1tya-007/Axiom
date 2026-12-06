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

export function HistoryChart({ points }: { points: HistoryPoint[] }) {
  const width = 320;
  const height = 140;
  const pad = 16;
  const coords = points.map((point, index) => {
    const x = pad + (index * (width - pad * 2)) / Math.max(points.length - 1, 1);
    const y = height - pad - point.completion * (height - pad * 2);
    return { ...point, x, y };
  });
  const d = coords.map((point, index) => `${index === 0 ? "M" : "L"}${point.x},${point.y}`).join(" ");

  return (
    <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Sample completion rate across six windows, ending at 82 percent">
      {[0.25, 0.5, 0.75].map((tick) => {
        const y = height - pad - tick * (height - pad * 2);
        return <line key={tick} x1={pad} x2={width - pad} y1={y} y2={y} stroke="#343b36" strokeWidth="1" />;
      })}
      <path d={d} fill="none" stroke="#c7f36b" strokeWidth="1.5" />
      {coords.map((point) => (
        <g key={point.label}>
          <circle cx={point.x} cy={point.y} r="2.5" fill="#c7f36b" />
          <text x={point.x} y={height - 2} textAnchor="middle" fill="#737d75" fontSize="10" fontFamily="var(--font-mono)">
            {point.label}
          </text>
        </g>
      ))}
    </svg>
  );
}

export function EfficiencyChart({ points }: { points: EfficiencyPoint[] }) {
  const width = 320;
  const height = 160;
  const pad = 22;
  const maxCalls = 30;
  const xOf = (calls: number) => pad + (calls / maxCalls) * (width - pad * 2);
  const yOf = (value: number) => height - pad - value * (height - pad * 2);

  return (
    <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Citation precision and evidence coverage against tool calls">
      <line x1={pad} y1={height - pad} x2={width - 8} y2={height - pad} stroke="#343b36" />
      <line x1={pad} y1={8} x2={pad} y2={height - pad} stroke="#343b36" />
      {points.map((point) => (
        <g key={point.id}>
          <circle cx={xOf(point.toolCalls)} cy={yOf(point.citationPrecision)} r="3.5" fill="#c7f36b" />
          <circle cx={xOf(point.toolCalls)} cy={yOf(point.coverage)} r="3" fill="none" stroke="#91b9d7" strokeWidth="1.25" />
        </g>
      ))}
      <text x={width / 2} y={height - 4} textAnchor="middle" fill="#737d75" fontSize="10">
        Tool calls
      </text>
    </svg>
  );
}
