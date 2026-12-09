import type { ActivityEvent } from "@/lib/types";
import { formatTimestamp } from "@/lib/formatters";

export function ActivityTimeline({
  events,
  disconnected = false,
}: {
  events: ActivityEvent[];
  disconnected?: boolean;
}) {
  return (
    <section className="activity" aria-label="Activity">
      <div className="activity-head">
        <div>
          <h2 className="section-heading">Activity</h2>
          <p className="meta">
            {disconnected
              ? "Event stream disconnected. Reconnecting."
              : events.length
                ? `${events.length} events`
                : "Waiting for the first event"}
          </p>
        </div>
        <span
          className={`activity-live${disconnected ? " is-stale" : ""}`}
          aria-hidden="true"
        />
      </div>
      {events.length === 0 ? (
        <div className="activity-empty">
          <p className="body-copy">No messages yet. Tool calls, plan updates, and status changes will land here as the run moves.</p>
        </div>
      ) : (
        <ol className="activity-body">
          {[...events].reverse().map((event, index) => (
            <li key={event.id} className="activity-row" data-latest={index === 0 ? "true" : undefined}>
              <time dateTime={event.at}>{formatTimestamp(event.at).replace(" IST", "")}</time>
              <span className="sev" data-severity={event.severity} aria-label={event.severity} />
              <span className="activity-copy">
                <span className="activity-message">{event.message}</span>
                {event.taskLabel ? (
                  <span className="activity-task">{event.taskLabel}</span>
                ) : null}
              </span>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
