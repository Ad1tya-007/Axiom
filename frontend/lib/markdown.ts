import type { Report } from "@/lib/types";
import { formatDate } from "@/lib/formatters";

function plain(text: string, sources: Report["sources"]) {
  return text.replace(/\{\{([a-z0-9_-]+)\}\}/g, (_, id: string) => {
    const index = sources.findIndex((source) => source.id === id);
    return index >= 0 ? `[${index + 1}]` : "";
  });
}

export function reportToMarkdown(report: Report) {
  const lines: string[] = [
    `---`,
    `title: ${JSON.stringify(report.title)}`,
    `note: Sample fixture report. Not a live retrieval.`,
    `run: ${report.runId}`,
    `generated: ${formatDate(report.generatedAt)}`,
    `---`,
    ``,
    `# ${report.title}`,
    ``,
    `> Sample report for ${report.runId}. Citation coverage in this fixture: ${report.citationCoverage.cited} of ${report.citationCoverage.claims} claims.`,
    ``,
    report.summary,
    ``,
  ];

  for (const block of report.blocks) {
    if (block.type === "heading") {
      lines.push(`## ${block.text}`, ``);
    } else if (block.type === "paragraph") {
      lines.push(plain(block.text, report.sources), ``);
    } else if (block.type === "list") {
      for (const item of block.items) lines.push(`- ${plain(item, report.sources)}`);
      lines.push(``);
    } else if (block.type === "callout") {
      lines.push(
        `**${block.title || "Note"}**`,
        ``,
        plain(block.body || block.text || "", report.sources),
        ``,
      );
    } else if (block.type === "table") {
      lines.push(block.caption, ``);
      lines.push(`| ${block.columns.join(" | ")} |`);
      lines.push(`| ${block.columns.map(() => "---").join(" | ")} |`);
      for (const row of block.rows) lines.push(`| ${row.join(" | ")} |`);
      lines.push(``);
    }
  }

  lines.push(`## Sources`, ``);
  report.sources.forEach((source, index) => {
    lines.push(`${index + 1}. ${source.title}. ${source.publisher}. ${source.url}`);
  });
  lines.push(``);
  return lines.join("\n");
}

export function downloadReport(report: Report) {
  const markdown = reportToMarkdown(report);
  const blob = new Blob([markdown], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `axiom-${report.runId}-sample-report.md`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}
