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
      <p className="body-copy" style={{ marginTop: 6, maxWidth: "62ch" }}>
        {body}
      </p>
      {action ? <div style={{ marginTop: 14 }}>{action}</div> : null}
    </div>
  );
}
