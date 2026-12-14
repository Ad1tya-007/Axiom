import type { ActivityEvent } from "./types";

export type EventStreamHandlers = {
  onEvent: (event: ActivityEvent) => void;
  onOpen: () => void;
  onDisconnect: () => void;
};

export type EventStreamOptions = {
  after?: number;
  seenIds?: Iterable<string>;
  reconnectDelayMs?: number;
  EventSourceImpl?: typeof EventSource;
};

export function openRunEventStream(
  buildUrl: (after?: number) => string,
  handlers: EventStreamHandlers,
  options?: EventStreamOptions,
) {
  let last = options?.after && options.after > 0 ? options.after : 0;
  let source: EventSource | null = null;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  let closed = false;
  const seen = new Set<string>(options?.seenIds ?? []);
  const reconnectDelayMs = options?.reconnectDelayMs ?? 1500;
  const EventSourceCtor = options?.EventSourceImpl ?? EventSource;

  function connect() {
    if (closed) return;
    source = new EventSourceCtor(buildUrl(last || undefined));
    source.addEventListener("activity", (frame) => {
      if (closed) return;
      const message = frame as MessageEvent<string>;
      let event: ActivityEvent;
      try {
        event = JSON.parse(message.data) as ActivityEvent;
      } catch {
        return;
      }
      const seq = Number(message.lastEventId || event.id);
      if (Number.isFinite(seq) && seq > last) last = seq;
      if (seen.has(event.id)) return;
      seen.add(event.id);
      handlers.onEvent(event);
    });
    source.onopen = () => {
      if (!closed) handlers.onOpen();
    };
    source.onerror = () => {
      if (closed) return;
      handlers.onDisconnect();
      if (source && source.readyState === EventSourceCtor.CLOSED && reconnectTimer === null) {
        reconnectTimer = setTimeout(() => {
          reconnectTimer = null;
          connect();
        }, reconnectDelayMs);
      }
    };
  }

  connect();
  return () => {
    closed = true;
    if (reconnectTimer !== null) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    source?.close();
  };
}
