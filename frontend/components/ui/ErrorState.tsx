import type { ReactNode } from "react";

export function ErrorState({
  title,
  body,
  action,
}: {
  title: string;
  body: string;
  action?: ReactNode;
}) {
  return (
    <div className="error-state panel" role="alert">
      <p className="meta-label">Error</p>
      <h2>{title}</h2>
      <p className="body-copy empty-copy">{body}</p>
      {action ? <div className="empty-action">{action}</div> : null}
    </div>
  );
}
