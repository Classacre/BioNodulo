// Draws only the rows in sight. Rows stand in blocks, and a block has the
// height of its rows until it was drawn once and measured: with wrapped lines
// nobody knows how high a row is before the browser has laid it out.
import { useCallback, useLayoutEffect, useMemo, useReducer, useRef, useState, type RefObject } from 'react';
import { flushSync } from 'react-dom';

const BLOCK_ROWS = 32;
/** Pixels drawn above and below what is in sight. */
const OVERSCAN = 500;
/** The window moves in steps of this many pixels, so most scroll events draw nothing. */
const STEP = 200;
/** Assumed before the area is measured, and under jsdom, which lays nothing out. */
const UNMEASURED = { height: 800, width: 1200 };

export interface RowBlock { index: number; top: number; from: number; to: number }

export interface RowWindow {
  scroller: RefObject<HTMLDivElement | null>;
  onScroll: () => void;
  /** Height of all rows together. */
  total: number;
  blocks: RowBlock[];
  /** For the element of each block, which has to name its number in data-block. */
  blockRef: (element: HTMLElement | null) => void;
  /** Brings a row into sight, whose element has to name its number in data-row. */
  reveal: (row: number) => void;
  /** The part of the width in sight, for a table that draws only those columns. */
  left: number;
  width: number;
}

const stepped = (value: number) => Math.floor(value / STEP) * STEP;

/**
 * `layout`: heights that were measured are forgotten when it changes. `kept`: a
 * row that stays drawn out of sight too, because something is typed in it.
 */
export function useRowWindow(count: number, rowHeight: number, wrapped: boolean, layout: unknown, kept?: number): RowWindow {
  const scroller = useRef<HTMLDivElement>(null);
  const [place, setPlace] = useState({ top: 0, left: 0, ...UNMEASURED });
  const [measuredAt, measured] = useReducer((times: number) => times + 1, 0);
  const [wanted, setWanted] = useState<{ row: number } | null>(null);
  const known = useMemo(() => ({ heights: new Map<number, number>(), of: [count, rowHeight, wrapped, layout] }), [count, rowHeight, wrapped, layout]);

  const offsets = useMemo(() => {
    const blocks = Math.ceil(count / BLOCK_ROWS);
    const next = new Float64Array(blocks + 1);
    for (let block = 0; block < blocks; block += 1) {
      const rows = Math.min(BLOCK_ROWS, count - block * BLOCK_ROWS);
      next[block + 1] = next[block] + (known.heights.get(block) ?? rows * rowHeight);
    }
    return { at: next, measuredAt };
  }, [count, rowHeight, known, measuredAt]);
  const latest = useRef({ offsets: offsets.at, known });
  useLayoutEffect(() => { latest.current = { offsets: offsets.at, known }; }, [offsets, known]);

  const look = useCallback(() => {
    const element = scroller.current;
    if (!element) return;
    const next = {
      top: stepped(element.scrollTop), left: stepped(element.scrollLeft),
      height: element.clientHeight || UNMEASURED.height, width: element.clientWidth || UNMEASURED.width,
    };
    setPlace(old => (old.top === next.top && old.left === next.left && old.height === next.height && old.width === next.width ? old : next));
  }, []);

  // Drawn before the browser paints: after a jump, as when the bar is dragged,
  // the area would else be empty for a moment.
  const onScroll = useCallback(() => flushSync(look), [look]);

  useLayoutEffect(() => {
    const element = scroller.current;
    if (!element) return undefined;
    look();
    const observer = new ResizeObserver(look);
    observer.observe(element);
    return () => observer.disconnect();
  }, [look]);

  const sizes = useRef<ResizeObserver | null>(null);
  useLayoutEffect(() => () => { sizes.current?.disconnect(); sizes.current = null; }, []);
  const blockRef = useCallback((element: HTMLElement | null) => {
    if (!element || !wrapped) return undefined;
    sizes.current ??= new ResizeObserver(entries => {
      const { offsets: at, known: now } = latest.current;
      let changed = false;
      for (const { target } of entries) {
        const block = Number((target as HTMLElement).dataset.block);
        const height = (target as HTMLElement).offsetHeight;
        if (!height || !(block + 1 < at.length)) continue;
        const before = at[block + 1] - at[block];
        if (Math.abs(before - height) < 1) continue;
        now.heights.set(block, height);
        changed = true;
        // What is in sight stays where it is when something above it turns out higher.
        const area = scroller.current;
        if (area && at[block + 1] <= area.scrollTop) area.scrollTop += height - before;
      }
      if (changed) measured();
    });
    const observer = sizes.current;
    observer.observe(element);
    return () => observer.unobserve(element);
  }, [wrapped]);

  const reveal = useCallback((row: number) => {
    const element = scroller.current;
    if (!element) return;
    const block = Math.floor(row / BLOCK_ROWS);
    const top = (latest.current.offsets[block] ?? 0) + (row - block * BLOCK_ROWS) * rowHeight;
    const inSight = top >= element.scrollTop && top + rowHeight * 3 <= element.scrollTop + element.clientHeight;
    if (!inSight) element.scrollTop = Math.max(0, top - element.clientHeight / 2);
    look();
    setWanted({ row });
  }, [rowHeight, look]);
  // Once the row is drawn its real place is known, and that of the hit in it.
  useLayoutEffect(() => {
    if (!wanted) return;
    const row = scroller.current?.querySelector(`[data-row="${wanted.row}"]`);
    (row?.querySelector('mark[data-current]') ?? row)?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
  }, [wanted]);

  const at = offsets.at;
  const from = place.top - OVERSCAN;
  const to = place.top + STEP + place.height + OVERSCAN;
  let first = 0;
  for (let last = at.length - 1; first < last;) {
    const middle = (first + last) >> 1;
    if (at[middle + 1] <= from) first = middle + 1;
    else last = middle;
  }
  // The place can lie behind the end of a list that just became shorter.
  first = Math.max(0, Math.min(first, at.length - 2));
  const blocks: RowBlock[] = [];
  const draw = (block: number) => blocks.push({ index: block, top: at[block], from: block * BLOCK_ROWS, to: Math.min(count, (block + 1) * BLOCK_ROWS) });
  let block = first;
  for (; block < at.length - 1 && (at[block] < to || block === first); block += 1) draw(block);
  const keptBlock = kept === undefined || kept >= count ? first : Math.floor(kept / BLOCK_ROWS);
  if (keptBlock < first || keptBlock >= block) draw(keptBlock);
  return { scroller, onScroll, total: at[at.length - 1], blocks, blockRef, reveal, left: place.left, width: place.width + STEP };
}
