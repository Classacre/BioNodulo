// The text of a file as it stands there, with the numbers of its lines. Only
// the lines in sight are drawn.
import { useEffect, useMemo } from 'react';
import { MAX_HITS, Marked, finder, type Finding } from './search';
import { useRowWindow } from './useRowWindow';

export const LINE_HEIGHT = 19;
/** A file can be a single line of many millions of letters; it is drawn in pieces of this length. */
const PIECE = 5000;
/** More lines than a browser can lay out one below the other. */
export const MAX_TEXT_LINES = 850_000;

/** `numbers`: of the line that begins with a piece, 0 where a line goes on. */
interface Pieces { starts: number[]; ends: number[]; numbers: number[]; lines: number }

function piecesOf(text: string): Pieces {
  const pieces: Pieces = { starts: [], ends: [], numbers: [], lines: 1 };
  let number = 1;
  for (let at = 0; at <= text.length && pieces.starts.length < MAX_TEXT_LINES; number += 1) {
    const found = text.indexOf('\n', at);
    const next = found < 0 ? text.length : found;
    // What ends the last line begins no other.
    if (at === text.length && number > 1) break;
    const end = next > at && text.charCodeAt(next - 1) === 13 ? next - 1 : next;
    let from = at;
    do {
      let to = Math.min(end, from + PIECE);
      // Not between the two halves of a letter.
      if (to < end && (text.charCodeAt(to) & 0xfc00) === 0xdc00) to += 1;
      pieces.starts.push(from);
      pieces.ends.push(to);
      pieces.numbers.push(from === at ? number : 0);
      from = to;
    } while (from < end);
    pieces.lines = number;
    at = next + 1;
  }
  return pieces;
}

function pieceAt({ starts }: Pieces, place: number): number {
  let first = 0;
  for (let last = starts.length; first < last - 1;) {
    const middle = (first + last) >> 1;
    if (starts[middle] <= place) first = middle;
    else last = middle;
  }
  return first;
}

export default function RawView({ name, text, wrap, finding, faultLine }: {
  name: string;
  text: string;
  wrap: boolean;
  finding: Finding;
  /** The line where a file is broken; it is marked and brought into sight. */
  faultLine?: number;
}) {
  const { query, current, onHits } = finding;
  const pieces = useMemo(() => piecesOf(text), [text]);
  const { scroller, onScroll, total, blocks, blockRef, reveal } = useRowWindow(pieces.starts.length, LINE_HEIGHT, wrap, text);
  const hits = useMemo(() => {
    const found: number[] = [];
    const find = finder(query);
    if (!find) return found;
    for (let hit = find.exec(text); hit && found.length < MAX_HITS; hit = find.exec(text)) {
      const piece = pieceAt(pieces, hit.index);
      if (piece !== found[found.length - 1]) found.push(piece);
      // The next hit is looked for in the next line: a line is one stop on the way.
      find.lastIndex = Math.max(find.lastIndex, pieces.ends[piece]);
    }
    return found;
  }, [query, text, pieces]);
  useEffect(() => onHits(hits.length), [hits, onHits]);
  const hit = hits[current];
  useEffect(() => { if (hit !== undefined) reveal(hit); }, [hit, reveal]);
  useEffect(() => { if (faultLine) reveal(Math.max(0, pieces.numbers.indexOf(faultLine))); }, [faultLine, pieces, reveal]);
  const digits = `${String(pieces.lines).length + 2}ch`;
  return (
    <div ref={scroller} className="file-text" data-wrap={wrap || undefined} role="region" aria-label={name} tabIndex={0} onScroll={onScroll}>
      <div style={{ position: 'relative', height: total }}>
        {blocks.map(block => (
          <div key={block.index} ref={blockRef} data-block={block.index} className="file-viewer-block" style={{ top: block.top }}>
            {Array.from({ length: block.to - block.from }, (_, at) => {
              const piece = block.from + at;
              const number = pieces.numbers[piece];
              return (
                <div key={piece} className="file-text-line" data-row={piece} data-fault={(number > 0 && number === faultLine) || undefined} style={{ paddingLeft: `calc(${digits} + 14px)` }}>
                  <span className="file-text-number" data-number={number || ''} style={{ width: digits }} aria-hidden="true" />
                  <Marked text={text.slice(pieces.starts[piece], pieces.ends[piece])} query={query} current={piece === hit} />
                </div>
              );
            })}
          </div>
        ))}
      </div>
    </div>
  );
}
