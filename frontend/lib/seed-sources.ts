export const MAX_SEED_URLS = 10;
export const MAX_SEED_DOCUMENTS = 5;
export const MAX_SEED_UPLOAD_BYTES = 5_000_000;
export const SEED_FILE_ACCEPT = ".pdf,.md,.markdown,.txt,application/pdf,text/markdown,text/plain";

export type SeedDocument = {
  id: string;
  filename: string;
  mediaType: string;
  charCount: number;
  pageCount?: number | null;
  title?: string | null;
  text?: string;
};

export function parseSeedUrlInput(raw: string): { urls: string[]; error: string | null } {
  const urls: string[] = [];
  const seen = new Set<string>();
  for (const part of raw.split(/[\s,]+/)) {
    const token = part.trim();
    if (!token) continue;
    let parsed: URL;
    try {
      parsed = new URL(token);
    } catch {
      return { urls: [], error: "Each seed must be a full http or https URL." };
    }
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return { urls: [], error: "Each seed must be a full http or https URL." };
    }
    const normalized = parsed.href.replace(/\/$/, "");
    if (seen.has(normalized)) continue;
    seen.add(normalized);
    urls.push(normalized);
  }
  if (urls.length > MAX_SEED_URLS) {
    return { urls: [], error: `Attach at most ${MAX_SEED_URLS} seed URLs.` };
  }
  return { urls, error: null };
}

export function validateSeedFile(file: { name: string; size: number; type: string }): string | null {
  const name = file.name.toLowerCase();
  const allowed =
    name.endsWith(".pdf") ||
    name.endsWith(".md") ||
    name.endsWith(".markdown") ||
    name.endsWith(".txt") ||
    file.type === "application/pdf" ||
    file.type === "text/markdown" ||
    file.type === "text/plain";
  if (!allowed) return "Upload a PDF or Markdown document.";
  if (file.size <= 0) return "Uploaded file is empty.";
  if (file.size > MAX_SEED_UPLOAD_BYTES) return "Uploaded file exceeds the 5 MB limit.";
  return null;
}

export function formatSeedCharCount(count: number): string {
  if (count < 1000) return `${count} chars`;
  return `${(count / 1000).toFixed(count >= 10_000 ? 0 : 1)}k chars`;
}

export function seedCount(urls: string[], documents: SeedDocument[]): number {
  return urls.length + documents.length;
}
