import type { ReactNode } from 'react';
import type { MatchRange } from './searchNodes';

/**
 * `text` in one element, with the matched ranges wrapped in <mark>. The
 * element's text content stays exactly `text`, so a search for the full name
 * still finds it.
 */
export default function HighlightedText({ text, ranges, className, id }: {
  text: string;
  ranges: readonly MatchRange[];
  className?: string;
  id?: string;
}) {
  const parts: ReactNode[] = [];
  let cursor = 0;
  for (const { start, end } of ranges) {
    const from = Math.max(start, cursor);
    const to = Math.min(end, text.length);
    if (to <= from) continue;
    if (from > cursor) parts.push(text.slice(cursor, from));
    parts.push(<mark key={from} className="search-highlight">{text.slice(from, to)}</mark>);
    cursor = to;
  }
  if (cursor < text.length) parts.push(text.slice(cursor));
  return <span id={id} className={className}>{parts}</span>;
}
