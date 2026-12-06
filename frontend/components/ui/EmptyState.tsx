import type { ReactNode } from "react";

export function EmptyState({
  title,
  body,
  action,
}: {
  title: string;
  body: string;
  action?: ReactNode;
}) {
  return (
    <div className="empty panel">
      <p className="meta-label">Nothing to show</p>
      <h2>{title}</h2>
      <p className="body-copy" style={{ marginTop: 6, maxWidth: "62ch" }}>
        {body}
      </p>
      {action ? <div style={{ marginTop: 14 }}>{action}</div> : null}
    </div>
  );
}
