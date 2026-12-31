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
      <p className="body-copy empty-copy">{body}</p>
      {action ? <div className="empty-action">{action}</div> : null}
    </div>
  );
}
