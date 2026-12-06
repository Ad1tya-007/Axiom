export function LoadingSkeleton({ label = "Loading" }: { label?: string }) {
  return (
    <div className="panel panel-pad" role="status" aria-live="polite" aria-label={label}>
      <div className="skeleton" style={{ height: 14, width: "28%" }} />
      <div className="skeleton" style={{ height: 12, width: "72%", marginTop: 12 }} />
      <div className="skeleton" style={{ height: 12, width: "56%", marginTop: 8 }} />
      <div className="skeleton" style={{ height: 120, width: "100%", marginTop: 16 }} />
    </div>
  );
}
