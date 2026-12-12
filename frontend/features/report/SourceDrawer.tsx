"use client";

import { Drawer, DrawerBackdrop, DrawerClose, DrawerContent, DrawerTitle } from "@ui-sdk/react/drawer";
import { ExternalLink, X } from "lucide-react";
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
        <div className="drawer-header-row">
          <span className="meta-label">Source</span>
          <DrawerClose className="icon-button" aria-label="Close source drawer">
            <X aria-hidden="true" />
          </DrawerClose>
        </div>

        <DrawerTitle className="source-drawer-title">
          {source?.title ?? "Source"}
        </DrawerTitle>

        {source ? (
          <div className="source-drawer-body">
            <div className="source-drawer-meta">
              <span className="source-monogram" aria-hidden="true">
                {(source.domain || source.publisher || "?").slice(0, 1).toUpperCase()}
              </span>
              <div>
                <p className="source-drawer-domain">
                  {source.publisher} · {source.domain}
                </p>
                <p className="meta" style={{ margin: "2px 0 0" }}>
                  Retrieved {formatTimestamp(source.retrievedAt)}
                </p>
              </div>
            </div>

            <div className="source-excerpt-card">
              <p className="meta-label" style={{ marginBottom: 6 }}>
                Excerpt
              </p>
              <p className="body-copy" style={{ margin: 0 }}>
                {source.excerpt}
              </p>
            </div>

            <div className="source-drawer-actions">
              <a
                className="btn btn-primary"
                href={source.url}
                target="_blank"
                rel="noreferrer"
              >
                Open source
                <ExternalLink aria-hidden="true" width={14} height={14} />
              </a>
              <DrawerClose className="btn">Close</DrawerClose>
            </div>
          </div>
        ) : null}
      </DrawerContent>
    </Drawer>
  );
}
