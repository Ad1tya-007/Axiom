import { eventsUrl } from "@/lib/api";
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
  return openRunEventStream((after) => eventsUrl(runId, after), handlers, options);
}
