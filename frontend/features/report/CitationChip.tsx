'use client';

import {
  HoverCard,
  HoverCardContent,
  HoverCardTrigger,
} from '@ui-sdk/react/hover-card';
import { formatDate } from '@/lib/formatters';
import type { Source } from '@/lib/types';

export function CitationChip({
  source,
  index,
  onOpen,
}: {
  source: Source;
  index: number;
  onOpen: (id: string) => void;
}) {
  return (
    <HoverCard key={index}>
      <HoverCardTrigger
        href={`#source-${source.id}`}
        className="cite"
        aria-label={`Source ${index}: ${source.title}`}
        onClick={(event) => {
          event.preventDefault();
          event.stopPropagation();
          onOpen(source.id);
        }}>
        {index}
      </HoverCardTrigger>
      <HoverCardContent>
        <div className="cite-preview-head">
          <span className="source-monogram" aria-hidden="true">
            {(source.domain || source.publisher || '?').slice(0, 1).toUpperCase()}
          </span>
          <span className="meta-label" style={{ textTransform: 'none', letterSpacing: 0 }}>
            {source.domain}
          </span>
          <span className="source-index" style={{ marginLeft: 'auto' }}>
            {index}
          </span>
        </div>
        <p className="cite-preview-title">{source.title}</p>
        <p className="meta" style={{ marginTop: 4 }}>
          {source.publisher} · {formatDate(source.retrievedAt)}
        </p>
        <p className="body-copy" style={{ margin: '8px 0 0', fontSize: 12.5, lineHeight: 1.5 }}>
          {source.excerpt}
        </p>
      </HoverCardContent>
    </HoverCard>
  );
}

export function RichText({
  text,
  sources,
  onOpen,
}: {
  text: string;
  sources: Source[];
  onOpen: (id: string) => void;
}) {
  const parts = (text ?? '').split(/(\{\{[a-z0-9_-]+\}\})/g);

  return (
    <>
      {parts.map((part, index) => {
        const match = part.match(/^\{\{([a-z0-9_-]+)\}\}$/);
        if (!match) return <span key={index}>{part}</span>;
        const sourceIndex = sources.findIndex(
          (source) => source.id === match[1],
        );
        const source = sources[sourceIndex];
        if (!source) return null;
        return (
          <CitationChip
            key={index}
            source={source}
            index={sourceIndex + 1}
            onOpen={onOpen}
          />
        );
      })}
    </>
  );
}
