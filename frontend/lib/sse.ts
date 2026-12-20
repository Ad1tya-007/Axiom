import { createEventsTicket, eventsUrl } from "@/lib/api";
import {
  openRunEventStream,
  type EventStreamHandlers,
  type EventStreamOptions,
} from "@/lib/sse-stream";

export function subscribeRunEvents(
  runId: string,
  handlers: EventStreamHandlers,
  options?: Omit<EventStreamOptions, "EventSourceImpl">,
) {
  return openRunEventStream(
    async (after) => {
      const { ticket } = await createEventsTicket(runId);
      return eventsUrl(runId, after, ticket);
    },
    handlers,
    options,
  );
}
