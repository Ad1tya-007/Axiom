import { RichText } from "@/features/report/CitationChip";
import type { Report, ReportBlock } from "@/lib/types";

export function ReportSection({
  block,
  sources,
  onOpen,
}: {
  block: ReportBlock;
  sources: Report["sources"];
  onOpen: (id: string) => void;
}) {
  if (block.type === "heading") {
    return (
      <h2 id={block.id}>
        {block.text}
      </h2>
    );
  }
  if (block.type === "paragraph") {
    return (
      <div className="rich">
        <RichText text={block.text} sources={sources} onOpen={onOpen} />
      </div>
    );
  }
  if (block.type === "list") {
    return (
      <ul>
        {block.items.map((item) => (
          <li key={item}>
            <RichText text={item} sources={sources} onOpen={onOpen} />
          </li>
        ))}
      </ul>
    );
  }
  if (block.type === "callout") {
    return (
      <aside className="callout" data-tone={block.tone}>
        <h3>{block.title}</h3>
        <div className="rich" style={{ margin: 0 }}>
          <RichText text={block.body} sources={sources} onOpen={onOpen} />
        </div>
      </aside>
    );
  }
  return (
    <figure style={{ margin: "12px 0 4px" }}>
      <figcaption className="meta" style={{ marginBottom: 6 }}>{block.caption}</figcaption>
      <table className="report-table">
        <thead>
          <tr>
            {block.columns.map((column) => (
              <th key={column} scope="col">{column}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {block.rows.map((row) => (
            <tr key={row.join("|")}>
              {row.map((cell) => (
                <td key={cell}>{cell}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </figure>
  );
}
