export function Mark({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path
        d="M12 2.5V21.5M4.5 6.8L19.5 17.2M19.5 6.8L4.5 17.2"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
      <path
        d="M12 5.5L17.5 8.8V15.2L12 18.5L6.5 15.2V8.8L12 5.5Z"
        stroke="var(--signal)"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      <circle cx="12" cy="12" r="2.2" fill="var(--signal)" />
    </svg>
  );
}
