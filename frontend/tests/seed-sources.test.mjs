import assert from "node:assert/strict";
import test from "node:test";

import {
  formatSeedCharCount,
  parseSeedUrlInput,
  seedCount,
  validateSeedFile,
} from "../lib/seed-sources.ts";

test("parseSeedUrlInput accepts http(s) URLs, deduplicates, and rejects other schemes", () => {
  const parsed = parseSeedUrlInput(
    "https://example.org/docs/wal/\nhttps://example.org/docs/wal https://arxiv.org/abs/1",
  );
  assert.equal(parsed.error, null);
  assert.deepEqual(parsed.urls, [
    "https://example.org/docs/wal",
    "https://arxiv.org/abs/1",
  ]);

  const bad = parseSeedUrlInput("file:///etc/passwd");
  assert.equal(bad.error, "Each seed must be a full http or https URL.");
});

test("validateSeedFile allows PDF and Markdown within the size bound", () => {
  assert.equal(validateSeedFile({ name: "notes.md", size: 120, type: "text/markdown" }), null);
  assert.equal(validateSeedFile({ name: "paper.pdf", size: 2048, type: "application/pdf" }), null);
  assert.equal(
    validateSeedFile({ name: "payload.bin", size: 12, type: "application/octet-stream" }),
    "Upload a PDF or Markdown document.",
  );
  assert.equal(
    validateSeedFile({ name: "huge.pdf", size: 6_000_000, type: "application/pdf" }),
    "Uploaded file exceeds the 5 MB limit.",
  );
});

test("formatSeedCharCount and seedCount summarize attached sources", () => {
  assert.equal(formatSeedCharCount(240), "240 chars");
  assert.equal(formatSeedCharCount(2400), "2.4k chars");
  assert.equal(seedCount(["https://example.org"], [{ id: "abc", filename: "a.md", mediaType: "text/markdown", charCount: 12 }]), 2);
});
