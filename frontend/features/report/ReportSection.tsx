import { RichText } from "@/features/report/CitationChip";
import { splitInspectableSentences } from "@/lib/claim-inspector";
import type { Report, ReportBlock } from "@/lib/types";

export function ReportSection({
  block,
  sources,
  onOpen,
  onFollowUp,
  selectedSentence,
  onInspect,
}: {
  block: ReportBlock;
  sources: Report["sources"];
  onOpen: (id: string) => void;
  onFollowUp?: (kind: "conflict" | "limitation", body: string) => void;
  selectedSentence?: string | null;
  onInspect?: (sentence: string) => void;
}) {
  if (block.type === "heading") {
    const id =
      block.id ||
      block.text
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "-")
        .replace(/^-|-$/g, "") ||
      "section";
    if (block.level === 3) {
      return <h3 id={id}>{block.text}</h3>;
    }
    return <h2 id={id}>{block.text}</h2>;
  }
  if (block.type === "paragraph") {
    return (
      <div className="rich">
        <InspectableText
          text={block.text ?? ""}
          sources={sources}
          onOpen={onOpen}
          selectedSentence={selectedSentence}
          onInspect={onInspect}
        />
      </div>
    );
  }
  if (block.type === "list") {
    return (
      <ul>
        {(block.items ?? []).map((item, index) => (
          <li key={`${index}-${item}`}>
            <InspectableText
              text={item ?? ""}
              sources={sources}
              onOpen={onOpen}
              selectedSentence={selectedSentence}
              onInspect={onInspect}
            />
          </li>
        ))}
      </ul>
    );
  }
  if (block.type === "callout") {
    // Live synthesis sometimes stores prose on `text` instead of `body`.
    const body = block.body || block.text || "";
    const followKind =
      block.tone === "conflict" || block.tone === "limitation" ? block.tone : null;
    return (
      <aside className="callout" data-tone={block.tone ?? "findings"}>
        <h3>{block.title || "Note"}</h3>
        <div className="rich" style={{ margin: 0 }}>
          <InspectableText
            text={body}
            sources={sources}
            onOpen={onOpen}
            selectedSentence={selectedSentence}
            onInspect={onInspect}
          />
        </div>
        {followKind && onFollowUp ? (
          <button
            type="button"
            className="btn btn-sm callout-follow-up"
            onClick={() => onFollowUp(followKind, body)}
          >
            {followKind === "conflict" ? "Follow up on this disagreement" : "Follow up on this limitation"}
          </button>
        ) : null}
      </aside>
    );
  }
  return (
    <figure style={{ margin: "12px 0 4px" }}>
      <figcaption className="meta" style={{ marginBottom: 6 }}>{block.caption}</figcaption>
      <table className="report-table">
        <thead>
          <tr>
            {block.columns.map((column, index) => (
              <th key={`${index}-${column}`} scope="col">{column}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {block.rows.map((row, rowIndex) => (
            <tr key={`${rowIndex}-${row.join("|")}`}>
              {row.map((cell, cellIndex) => (
                <td key={`${cellIndex}-${cell}`}>
                  <InspectableText
                    text={cell ?? ""}
                    sources={sources}
                    onOpen={onOpen}
                    selectedSentence={selectedSentence}
                    onInspect={onInspect}
                  />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </figure>
  );
}

export function InspectableText({
  text,
  sources,
  onOpen,
  selectedSentence,
  onInspect,
}: {
  text: string;
  sources: Report["sources"];
  onOpen: (id: string) => void;
  selectedSentence?: string | null;
  onInspect?: (sentence: string) => void;
}) {
  if (!onInspect) {
    return <RichText text={text} sources={sources} onOpen={onOpen} />;
  }
  const sentences = splitInspectableSentences(text);
  if (sentences.length === 0) {
    return <RichText text={text} sources={sources} onOpen={onOpen} />;
  }
  return (
    <>
      {sentences.map((sentence, index) => {
        const selected = selectedSentence === sentence;
        return (
          <button
            key={`${index}-${sentence}`}
            type="button"
            className={`claim-sentence${selected ? " is-selected" : ""}`}
            aria-pressed={selected}
            onClick={() => onInspect(sentence)}
          >
            <RichText text={sentence} sources={sources} onOpen={onOpen} />
            {index < sentences.length - 1 ? " " : null}
          </button>
        );
      })}
    </>
  );
}
