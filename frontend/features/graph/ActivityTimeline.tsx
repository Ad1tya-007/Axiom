import type { ActivityEvent } from "@/lib/types";
import { formatTimestamp } from "@/lib/formatters";

export function ActivityTimeline({ events, disconnected = false }: { events: ActivityEvent[]; disconnected?: boolean }) {
  return (
    <section className="activity" aria-label="Activity">
      <div className="activity-head">
        <h2 className="section-heading">Activity</h2>
        <p className="meta">{disconnected ? "Event stream disconnected. Reconnecting." : "Live activity"}</p>
      </div>
      <ol className="activity-body" style={{ listStyle: "none", margin: 0 }}>
        {events.map((event) => (
          <li key={event.id} className="activity-row">
            <time dateTime={event.at}>{formatTimestamp(event.at).replace(" IST", "")}</time>
            <span className="sev" data-severity={event.severity} aria-label={event.severity} />
            <span>
              <span style={{ color: "var(--text-primary)" }}>{event.message}</span>
              {event.taskLabel ? <span className="meta"> · {event.taskLabel}</span> : null}
            </span>
          </li>
        ))}
      </ol>
    </section>
  );
}
