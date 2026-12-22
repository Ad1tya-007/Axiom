"use client";

import { useEffect, useState } from "react";
import {
  Popover,
  PopoverContent,
  PopoverDescription,
  PopoverTitle,
  PopoverTrigger,
} from "@ui-sdk/react/popover";
import { Check, Copy, Link2, Share2, Unlink } from "lucide-react";
import { createRunShare, getRunShare, revokeRunShare } from "@/lib/api";
import type { ShareStatus } from "@/lib/types";

function absoluteShareUrl(sharePath: string) {
  return new URL(sharePath, window.location.origin).toString();
}

export function SharePopover({
  runId,
  announce,
}: {
  runId: string;
  announce: (message: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState<ShareStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    void getRunShare(runId).then(
      (next) => {
        if (!cancelled) setStatus(next);
      },
      () => {
        if (!cancelled) setError("Share status could not be loaded.");
      },
    );
    return () => {
      cancelled = true;
    };
  }, [open, runId]);

  const shareUrl = status?.share ? absoluteShareUrl(status.share.sharePath) : "";

  async function createLink() {
    setBusy(true);
    setError("");
    try {
      const next = await createRunShare(runId);
      setStatus(next);
      announce("Created a read-only share link.");
    } catch {
      setError("The share link could not be created.");
    } finally {
      setBusy(false);
    }
  }

  async function copyLink() {
    if (!shareUrl) return;
    try {
      await navigator.clipboard.writeText(shareUrl);
      setCopied(true);
      announce("Copied the share link.");
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setError("The share link could not be copied.");
    }
  }

  async function revokeLink() {
    setBusy(true);
    setError("");
    try {
      await revokeRunShare(runId);
      setStatus((current) =>
        current
          ? { ...current, active: false, share: null }
          : current,
      );
      announce("Revoked the share link.");
    } catch {
      setError("The share link could not be revoked.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        className="btn btn-sm"
        onClick={() => {
          setError("");
          setCopied(false);
        }}>
        <Share2 aria-hidden="true" />
        Share
      </PopoverTrigger>
      <PopoverContent className="share-popover" side="bottom" align="end">
        <PopoverTitle className="share-popover-title">Share report</PopoverTitle>
        <PopoverDescription className="share-popover-copy">
          Anyone with the link can read this report, citations, critic verdicts,
          and approval snapshot. Account details stay private.
        </PopoverDescription>

        {error ? <p className="share-popover-error">{error}</p> : null}

        {status && !status.shareable ? (
          <p className="meta">This run is not ready to share yet.</p>
        ) : null}

        {status?.shareable && !status.active ? (
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={busy}
            onClick={() => void createLink()}>
            <Link2 aria-hidden="true" />
            Create link
          </button>
        ) : null}

        {status?.active && status.share ? (
          <div className="share-popover-active">
            <label className="field">
              <span className="meta-label">Read-only link</span>
              <input className="share-link-input" readOnly value={shareUrl} />
            </label>
            <div className="share-popover-actions">
              <button
                type="button"
                className="btn btn-sm"
                disabled={busy}
                onClick={() => void copyLink()}>
                {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
                {copied ? "Copied" : "Copy link"}
              </button>
              <button
                type="button"
                className="btn btn-sm"
                disabled={busy}
                onClick={() => void revokeLink()}>
                <Unlink aria-hidden="true" />
                Revoke link
              </button>
            </div>
          </div>
        ) : null}
      </PopoverContent>
    </Popover>
  );
}
