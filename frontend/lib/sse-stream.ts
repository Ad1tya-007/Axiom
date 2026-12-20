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

export function buildEventsUrl(
  base: string,
  id: string,
  after?: number,
  ticket?: string,
): string {
  const normalizedBase = base.replace(/\/+$/, "");
  const params = new URLSearchParams();
  if (after && after > 0) params.set("after", String(after));
  if (ticket) params.set("ticket", ticket);
  const query = params.toString();
  return `${normalizedBase}/api/runs/${id}/events${query ? `?${query}` : ""}`;
}

function isTerminalAuthOrMissingError(error: unknown): boolean {
  if (!error || typeof error !== "object") return false;
  const status = (error as { status?: unknown }).status;
  return status === 401 || status === 403 || status === 404;
}

export function openRunEventStream(
  buildUrl: (after?: number) => string | Promise<string>,
  handlers: EventStreamHandlers,
  options?: EventStreamOptions,
) {
  let last = options?.after && options.after > 0 ? options.after : 0;
  let source: EventSource | null = null;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  let closed = false;
  let generation = 0;
  const seen = new Set<string>(options?.seenIds ?? []);
  const reconnectDelayMs = options?.reconnectDelayMs ?? 1500;
  const EventSourceCtor = options?.EventSourceImpl ?? EventSource;

  function scheduleReconnect() {
    if (closed || reconnectTimer !== null) return;
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      connect();
    }, reconnectDelayMs);
  }

  function attach(url: string, currentGen: number) {
    if (closed || currentGen !== generation) return;
    const nextSource = new EventSourceCtor(url);
    source = nextSource;
    nextSource.addEventListener("activity", (frame) => {
      if (closed || currentGen !== generation) return;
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
    nextSource.onopen = () => {
      if (!closed && currentGen === generation) handlers.onOpen();
    };
    nextSource.onerror = () => {
      if (closed || currentGen !== generation) return;
      handlers.onDisconnect();
      if (nextSource.readyState === EventSourceCtor.CLOSED) {
        scheduleReconnect();
      }
    };
  }

  function connect() {
    if (closed) return;
    generation += 1;
    const currentGen = generation;
    let resolved: string | Promise<string>;
    try {
      resolved = buildUrl(last || undefined);
    } catch (error) {
      handlers.onDisconnect();
      if (!isTerminalAuthOrMissingError(error)) {
        scheduleReconnect();
      }
      return;
    }

    if (typeof resolved === "string") {
      attach(resolved, currentGen);
      return;
    }

    void resolved.then(
      (url) => {
        attach(url, currentGen);
      },
      (error) => {
        if (closed || currentGen !== generation) return;
        handlers.onDisconnect();
        if (!isTerminalAuthOrMissingError(error)) {
          scheduleReconnect();
        }
      },
    );
  }

  connect();
  return () => {
    closed = true;
    generation += 1;
    if (reconnectTimer !== null) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    source?.close();
    source = null;
  };
}
