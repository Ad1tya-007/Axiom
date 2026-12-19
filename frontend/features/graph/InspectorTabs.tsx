"use client";

import { Tabs, TabsList, TabsPanel, TabsTab } from "@ui-sdk/react/tabs";
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@ui-sdk/react/collapsible";
import { ChevronDown, ExternalLink } from "lucide-react";
import { EvidenceRow } from "@/features/graph/EvidenceRow";
import { EmptyState } from "@/components/ui/EmptyState";
import { formatLatency, toolCallStatusBadges } from "@/lib/trace-format";
import type { GraphNode, ToolCallRecord } from "@/lib/types";

export type InspectorTabValue = "overview" | "tools" | "input" | "output" | "sources";

export function InspectorTabs({
  node,
  initialTab = "overview",
}: {
  node: GraphNode;
  initialTab?: InspectorTabValue;
}) {
  const toolCalls = node.toolCalls ?? [];

  return (
    <Tabs defaultValue={initialTab}>
      <TabsList aria-label="Node details">
        <TabsTab value="overview">Overview</TabsTab>
        <TabsTab value="tools">
          Tool calls{toolCalls.length > 0 ? ` (${toolCalls.length})` : ""}
        </TabsTab>
        <TabsTab value="input">Input</TabsTab>
        <TabsTab value="output">Output</TabsTab>
        <TabsTab value="sources">Sources</TabsTab>
      </TabsList>
      <TabsPanel value="overview">
        <p className="body-copy" style={{ marginTop: 0 }}>{node.summary}</p>
        {node.error ? (
          <div className="error-block">
            <strong>{node.error.class}</strong>
            <p>{node.error.message}</p>
          </div>
        ) : null}
      </TabsPanel>
      <TabsPanel value="tools">
        {toolCalls.length === 0 ? (
          <EmptyState
            title="No tool calls"
            body="No external or calculator tool calls have been recorded for this node."
          />
        ) : (
          <ol className="tool-call-list">
            {toolCalls.map((call) => (
              <ToolCallCard key={call.id} call={call} />
            ))}
          </ol>
        )}
      </TabsPanel>
      <TabsPanel value="input">
        <Payload title="Input" value={node.input} />
      </TabsPanel>
      <TabsPanel value="output">
        {node.output ? (
          <Payload title="Output" value={node.output} />
        ) : (
          <EmptyState title="No output yet" body="This task has not committed a result in the sample." />
        )}
      </TabsPanel>
      <TabsPanel value="sources">
        {node.sources.length === 0 ? (
          <EmptyState title="No sources" body="Nothing has been stored for this task." />
        ) : (
          node.sources.map((source) => <EvidenceRow key={source.id} source={source} />)
        )}
      </TabsPanel>
    </Tabs>
  );
}

function ToolCallCard({ call }: { call: ToolCallRecord }) {
  const badges = toolCallStatusBadges(call);
  const isHttpUrl = Boolean(call.url && /^https?:\/\//i.test(call.url));

  return (
    <li className="tool-call-card">
      <div className="tool-call-head">
        <span className="tool-call-name">{call.toolName}</span>
        <div className="tool-call-badges">
          {badges.map((badge) => (
            <span key={badge.label} className={`trace-badge is-${badge.tone}`}>
              {badge.label}
            </span>
          ))}
          <span className="meta tool-call-latency">{formatLatency(call.latencyMs)}</span>
        </div>
      </div>

      {call.query ? (
        <p className="tool-call-target">
          <span className="tool-call-target-label">Query</span>
          <span>{call.query}</span>
        </p>
      ) : null}

      {call.url ? (
        <p className="tool-call-target">
          <span className="tool-call-target-label">URL</span>
          {isHttpUrl ? (
            <a
              className="tool-call-url"
              href={call.url}
              target="_blank"
              rel="noreferrer"
            >
              <span>{call.url}</span>
              <ExternalLink aria-hidden="true" width={11} height={11} />
            </a>
          ) : (
            <span className="tool-call-url">{call.url}</span>
          )}
        </p>
      ) : null}

      {call.expression ? (
        <p className="tool-call-target">
          <span className="tool-call-target-label">Expr</span>
          <code>{call.expression}</code>
        </p>
      ) : null}

      {!call.query && !call.url && !call.expression && call.target ? (
        <p className="tool-call-target">
          <span>{call.target}</span>
        </p>
      ) : null}

      {call.errorMessage ? (
        <p className="tool-call-error">
          {call.policyBlocked ? "Policy block: " : ""}
          {call.errorMessage}
        </p>
      ) : null}
    </li>
  );
}

function Payload({ title, value }: { title: string; value: Record<string, unknown> }) {
  return (
    <Collapsible defaultOpen>
      <CollapsibleTrigger>
        {title}
        <ChevronDown aria-hidden="true" />
      </CollapsibleTrigger>
      <CollapsiblePanel>
        <pre className="payload">{JSON.stringify(value, null, 2)}</pre>
      </CollapsiblePanel>
    </Collapsible>
  );
}
