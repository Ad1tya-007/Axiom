export function Mark({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 22 22" aria-hidden="true">
      <rect x="1.5" y="1.5" width="19" height="19" fill="none" stroke="currentColor" strokeWidth="1.25" />
      <path d="M1.5 15.5H6.5V21" fill="none" stroke="currentColor" strokeWidth="1.25" />
      <rect x="13" y="5" width="4" height="4" fill="var(--signal)" />
    </svg>
  );
}
