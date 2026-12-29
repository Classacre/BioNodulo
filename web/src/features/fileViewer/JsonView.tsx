// JSON with two spaces for each level, coloured by kind; objects and lists
// fold. One line is the chosen one: the arrow keys move it and fold it, and
// the line below the view says its path. How it reads the file is in json.ts.
import { useEffect, useId, useMemo, useState, type KeyboardEvent, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { copyText } from '../runs/runDetail';
import Icon from '../../components/ui/Icon';
import { MAX_INDENT, isFoldable, kindOf, pathOf, shownLines, type JsonLines } from './json';
import { LINE_HEIGHT } from './RawView';
import { MAX_HITS, Marked, finder, type Finding } from './search';
import { useRowWindow } from './useRowWindow';
import '../../i18n/locales/en-surfaces/fileViewer';

/** Letters of a text that are drawn; a picture in a notebook is a text of millions. */
const TEXT_LETTERS = 2000;
/** What a folded entry shows of itself. */
const GLIMPSE_LETTERS = 120;

export interface JsonViewProps {
  name: string;
  lines: JsonLines;
  wrap: boolean;
  finding: Finding;
  folded: ReadonlySet<number>;
  onFold: (folded: ReadonlySet<number>) => void;
}

export default function JsonView({ name, lines, wrap, finding, folded, onFold }: JsonViewProps) {
  const { t, i18n } = useTranslation();
  const { query, current, onHits } = finding;
  const id = useId();
  const { text } = lines;
  const shown = useMemo(() => shownLines(lines, folded), [lines, folded]);
  const [chosen, setChosen] = useState(0);
  const { scroller, onScroll, total, blocks, blockRef, reveal } = useRowWindow(shown.length, LINE_HEIGHT, wrap, shown);

  /** Where a line stands among those that show, or the one that hides it. */
  const placeOf = (line: number) => {
    let first = 0;
    for (let last = shown.length; first < last - 1;) {
      const middle = (first + last) >> 1;
      if (shown[middle] <= line) first = middle;
      else last = middle;
    }
    return first;
  };

  const hits = useMemo(() => {
    const found: number[] = [];
    const find = finder(query);
    if (!find) return found;
    // Both the hits and the lines go through the text from its start to its end.
    let line = 0;
    for (const hit of text.matchAll(find)) {
      const end = hit.index + hit[0].length;
      const holds = (at: number) => (lines.nameStart[at] >= 0 && hit.index >= lines.nameStart[at] && end <= lines.nameEnd[at])
        || (lines.kind[at] > 2 && hit.index >= lines.start[at] && end <= lines.end[at]);
      const from = (at: number) => (lines.nameStart[at] >= 0 ? lines.nameStart[at] : lines.start[at]);
      while (line + 1 < lines.count && from(line + 1) <= hit.index) line += 1;
      if (holds(line) && found[found.length - 1] !== line) found.push(line);
      if (found.length >= MAX_HITS) break;
    }
    return found;
  }, [query, text, lines]);
  useEffect(() => onHits(hits.length), [hits, onHits]);
  const hit = hits[current];
  useEffect(() => {
    if (hit === undefined) return;
    setChosen(hit);
    // A hit inside something folded opens what is around it.
    const open = new Set(folded);
    for (let around = lines.parent[hit]; around >= 0; around = lines.parent[around]) open.delete(around);
    if (open.size !== folded.size) onFold(open);
    // Only another hit unfolds; what a person folds afterwards stays folded.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hit, lines]);
  useEffect(() => {
    if (hit !== undefined) reveal(placeOf(hit));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hit, reveal, shown]);

  const fold = (line: number, to = !folded.has(line)) => {
    if (!isFoldable(lines, line) || to === folded.has(line)) return;
    const next = new Set(folded);
    if (to) next.add(line);
    else next.delete(line);
    onFold(next);
  };
  const choose = (line: number) => {
    setChosen(line);
    reveal(placeOf(line));
  };
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    // A line that closes something is no entry: the arrows pass it by.
    const step = (by: number) => {
      let place = placeOf(chosen) + by;
      while (place > 0 && place < shown.length && kindOf(lines, shown[place]) === 'close') place += by;
      if (place >= 0 && place < shown.length && kindOf(lines, shown[place]) !== 'close') choose(shown[place]);
    };
    const canFold = isFoldable(lines, chosen);
    if (event.key === 'ArrowDown') step(1);
    else if (event.key === 'ArrowUp') step(-1);
    else if (event.key === 'ArrowRight') { if (canFold && folded.has(chosen)) fold(chosen, false); else if (canFold) step(1); }
    else if (event.key === 'ArrowLeft') { if (canFold && !folded.has(chosen)) fold(chosen, true); else if (lines.parent[chosen] >= 0) choose(lines.parent[chosen]); }
    else if (event.key === 'Enter' || event.key === ' ') fold(chosen);
    else return;
    event.preventDefault();
  };

  const valueOf = (line: number, marked: boolean): ReactNode => {
    const kind = kindOf(lines, line);
    if (kind === 'object' || kind === 'array') {
      const [first, last] = kind === 'object' ? '{}' : '[]';
      if (!isFoldable(lines, line)) return first + last;
      if (!folded.has(line)) return first;
      const inside = text.slice(lines.start[line] + 1, Math.min(lines.end[line] - 1, lines.start[line] + 1 + GLIMPSE_LETTERS * 3)).replace(/\s+/g, ' ').trim();
      const whole = inside.length <= GLIMPSE_LETTERS && lines.end[line] - lines.start[line] - 2 <= GLIMPSE_LETTERS * 3;
      return (
        <>
          {first}<span className="file-json-glimpse"> {whole ? inside : `${inside.slice(0, GLIMPSE_LETTERS)}…`} </span>{last}
        </>
      );
    }
    const end = lines.end[line];
    const rest = end - lines.start[line] - TEXT_LETTERS;
    return (
      <>
        <Marked text={text.slice(lines.start[line], rest > 0 ? end - rest : end)} query={query} current={marked} />
        {rest > 0 && <span className="file-json-count">… {t('fileViewer.moreLetters', { count: rest, shown: rest.toLocaleString(i18n.language) })}</span>}
      </>
    );
  };

  const path = pathOf(lines, chosen);
  return (
    <>
      <div
        ref={scroller} className="file-json" data-wrap={wrap || undefined} role="tree" aria-label={name} tabIndex={0} onScroll={onScroll} onKeyDown={onKeyDown}
        aria-activedescendant={`${id}${chosen}`}
      >
        <div role="presentation" style={{ position: 'relative', height: total }}>
          {blocks.map(block => (
            <div key={block.index} ref={blockRef} data-block={block.index} role="presentation" className="file-viewer-block" style={{ top: block.top }}>
              {Array.from({ length: block.to - block.from }, (_, at) => {
                const line = shown[block.from + at];
                const kind = kindOf(lines, line);
                const canFold = isFoldable(lines, line);
                const isFolded = canFold && folded.has(line);
                const nameStart = lines.nameStart[line];
                const depth = Math.min(MAX_INDENT, lines.depth[line]);
                return (
                  <div
                    key={line} id={`${id}${line}`} className="file-json-line" data-row={block.from + at} data-chosen={line === chosen || undefined}
                    {...(kind === 'close' ? { role: 'presentation' } : {
                      role: 'treeitem', 'aria-level': lines.depth[line] + 1, 'aria-expanded': canFold ? !isFolded : undefined, 'aria-selected': line === chosen,
                      onClick: () => setChosen(line),
                    })}
                    style={{ paddingLeft: `calc(${depth * 2}ch + 24px)` }}
                  >
                    {canFold && (
                      <button
                        type="button" tabIndex={-1} className="file-json-fold" style={{ left: `calc(${depth * 2}ch + 5px)` }}
                        aria-label={t(isFolded ? 'fileViewer.unfold' : 'fileViewer.fold')} onClick={() => fold(line)}
                      >
                        <Icon name={isFolded ? 'chevronRight' : 'chevronDown'} size={12} />
                      </button>
                    )}
                    {nameStart >= 0 && (
                      <><span className="file-json-name"><Marked text={text.slice(nameStart, lines.nameEnd[line])} query={query} current={line === hit} /></span>{': '}</>
                    )}
                    <span className={`file-json-${kind}`}>{kind === 'close' ? text[lines.start[line]] : valueOf(line, line === hit)}</span>
                    {lines.comma[isFolded ? lines.close[line] : line] ? ',' : ''}
                    {canFold && (
                      <span className="file-json-count">{t('fileViewer.entries', { count: lines.entries[line], shown: lines.entries[line].toLocaleString(i18n.language) })}</span>
                    )}
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      </div>
      <div className="file-json-path">
        <code title={path}>{path}</code>
        <button type="button" className="btn btn-sm" onClick={() => { void copyText(path); }}><Icon name="copy" size={12} /> {t('fileViewer.copyPath')}</button>
      </div>
    </>
  );
}
