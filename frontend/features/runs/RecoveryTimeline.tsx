"use client";

import { deriveRecoveryPlayback, survivingWorkLabel } from "@/lib/recovery-timeline";
import { formatTimestamp } from "@/lib/formatters";
import type { Graph, Run, RunTrace } from "@/lib/types";

export function RecoveryTimeline({
  run,
  graph,
  trace,
  index,
  onIndexChange,
}: {
  run: Run;
  graph: Graph;
  trace?: RunTrace;
  index: number | null;
  onIndexChange: (index: number | null) => void;
}) {
  const playback = deriveRecoveryPlayback({ run, graph, trace, index });
  if (playback.events.length === 0 && run.status !== "failed" && run.status !== "paused") {
    return null;
  }

  return (
    <section className="recovery-timeline" aria-label="Recovery timeline">
      <div className="recovery-timeline-head">
        <div>
          <p className="meta-label">Recovery timeline</p>
          <p className="meta">{playback.note}</p>
          <p className="meta">{survivingWorkLabel(trace)}</p>
        </div>
        {index != null ? (
          <button type="button" className="btn btn-sm" onClick={() => onIndexChange(null)}>
            Return to live state
          </button>
        ) : null}
      </div>
      {playback.events.length > 0 ? (
        <>
          <label className="meta-label" htmlFor="recovery-scrubber">
            Scrub recorded events
          </label>
          <input
            id="recovery-scrubber"
            type="range"
            min={0}
            max={playback.events.length - 1}
            value={playback.index}
            onChange={(event) => onIndexChange(Number(event.target.value))}
          />
          <ol className="recovery-event-list">
            {playback.events.map((event, eventIndex) => (
              <li key={event.id}>
                <button
                  type="button"
                  className={`recovery-event-btn${eventIndex === playback.index ? " is-selected" : ""}`}
                  onClick={() => onIndexChange(eventIndex)}
                >
                  <time dateTime={event.at}>{formatTimestamp(event.at)}</time>
                  <span>{event.label}</span>
                </button>
              </li>
            ))}
          </ol>
        </>
      ) : (
        <p className="meta">Resume and collected-data download stay available. No recorded events can be replayed yet.</p>
      )}
    </section>
  );
}
