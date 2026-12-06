import type { Source } from "@/lib/types";
import { formatDate } from "@/lib/formatters";

export function EvidenceRow({ source, onOpen }: { source: Source; onOpen?: (id: string) => void }) {
  const content = (
    <>
      <span className="monogram" aria-hidden="true">
        {source.domain.slice(0, 1).toUpperCase()}
      </span>
      <span style={{ minWidth: 0 }}>
        <h3>{source.title}</h3>
        <p className="meta" style={{ marginTop: 2 }}>
          {source.domain} · {formatDate(source.retrievedAt)}
        </p>
        <p className="body-copy" style={{ margin: "4px 0 0", fontSize: 12, display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical", overflow: "hidden" }}>
          {source.excerpt}
        </p>
      </span>
    </>
  );

  if (!onOpen) {
    return <div className="evidence">{content}</div>;
  }

  return (
    <button type="button" className="evidence" onClick={() => onOpen(source.id)} style={{ width: "100%", textAlign: "left", background: "none", borderLeft: 0, borderRight: 0, borderTop: "1px solid var(--border-subtle)", borderBottom: 0, color: "inherit" }}>
      {content}
    </button>
  );
}
