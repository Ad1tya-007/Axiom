"use client";

import { Drawer, DrawerBackdrop, DrawerClose, DrawerContent, DrawerTitle } from "@ui-sdk/react/drawer";
import { ExternalLink } from "lucide-react";
import { formatTimestamp } from "@/lib/formatters";
import type { Source } from "@/lib/types";

export function SourceDrawer({
  source,
  onOpenChange,
}: {
  source: Source | null;
  onOpenChange: (open: boolean) => void;
}) {
  return (
    <Drawer open={source != null} onOpenChange={onOpenChange} side="right">
      <DrawerBackdrop />
      <DrawerContent>
        <p className="meta-label">Source</p>
        <DrawerTitle className="section-heading" style={{ marginTop: 8, fontSize: 18, lineHeight: 1.35 }}>
          {source?.title ?? "Source"}
        </DrawerTitle>
        {source ? (
          <div style={{ marginTop: 12 }}>
            <p className="meta">
              {source.publisher} · {source.domain}
            </p>
            <p className="meta" style={{ marginTop: 4 }}>Retrieved {formatTimestamp(source.retrievedAt)}</p>
            <p className="body-copy" style={{ marginTop: 14 }}>{source.excerpt}</p>
            <p className="meta" style={{ marginTop: 14 }}>
              The link is the fixture URL. This demo does not fetch the page.
            </p>
            <a className="btn" style={{ marginTop: 12 }} href={source.url} target="_blank" rel="noreferrer">
              Open link
              <ExternalLink aria-hidden="true" width={14} height={14} />
            </a>
          </div>
        ) : null}
        <DrawerClose className="btn" style={{ marginTop: 16 }}>
          Close
        </DrawerClose>
      </DrawerContent>
    </Drawer>
  );
}
