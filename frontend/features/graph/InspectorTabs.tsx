"use client";

import { Tabs, TabsList, TabsPanel, TabsTab } from "@ui-sdk/react/tabs";
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@ui-sdk/react/collapsible";
import { ChevronDown } from "lucide-react";
import { EvidenceRow } from "@/features/graph/EvidenceRow";
import { EmptyState } from "@/components/ui/EmptyState";
import type { GraphNode } from "@/lib/types";

export function InspectorTabs({ node }: { node: GraphNode }) {
  return (
    <Tabs defaultValue="overview">
      <TabsList aria-label="Node details">
        <TabsTab value="overview">Overview</TabsTab>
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
