import { eventsUrl } from "@/lib/api";
import type { ActivityEvent } from "@/lib/types";

type Handlers = {
  onEvent: (event: ActivityEvent) => void;
  onOpen: () => void;
  onDisconnect: () => void;
};

export function subscribeRunEvents(runId: string, handlers: Handlers) {
  let last = 0;
  let source: EventSource | null = null;
  let closed = false;
  const seen = new Set<string>();

  function connect() {
    if (closed) return;
    source = new EventSource(eventsUrl(runId, last || undefined));
    source.addEventListener("activity", (frame) => {
      const message = frame as MessageEvent<string>;
      if (message.lastEventId) last = Number(message.lastEventId) || last;
      let event: ActivityEvent;
      try {
        event = JSON.parse(message.data) as ActivityEvent;
      } catch {
        return;
      }
      if (seen.has(event.id)) return;
      seen.add(event.id);
      handlers.onEvent(event);
    });
    source.onopen = () => handlers.onOpen();
    source.onerror = () => handlers.onDisconnect();
  }

  connect();
  return () => {
    closed = true;
    source?.close();
  };
}
