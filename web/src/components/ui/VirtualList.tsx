// Windowed list: mounts only the rows in and near the viewport, so a list of a
// thousand rows costs the DOM of a screenful. Row heights are known up front
// (a function of the row, so headers and items may differ); rows are placed
// by offset and never measured.
import { useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type HTMLAttributes, type ReactNode } from 'react';

// Until the container has been measured (and under jsdom, which never lays
// out) assume a viewport this tall, so the first screen of rows renders.
const UNMEASURED_HEIGHT = 800;

export interface VirtualListProps<T> extends Omit<HTMLAttributes<HTMLDivElement>, 'children'> {
  items: readonly T[];
  /** Height of a row in px, including any spacing below it. */
  rowHeight: (item: T, index: number) => number;
  rowKey: (item: T, index: number) => string;
  renderRow: (item: T, index: number) => ReactNode;
  /** Class of the element that holds each row. */
  rowClassName?: (item: T, index: number) => string | undefined;
  /** Pixels rendered beyond each edge of the viewport. */
  overscan?: number;
  /**
   * Key of a row to bring into view, scrolling as little as possible, each
   * time the key changes (keyboard focus). A list that changes around an
   * unchanged key keeps its scroll position.
   */
  scrollToKey?: string;
  /**
   * Key of a row that stays mounted when it scrolls out of the window: the
   * row a combobox names as its active descendant must exist.
   */
  keepMountedKey?: string;
  /** Attributes of the element that holds the rows (a listbox's role, id and label). */
  listProps?: HTMLAttributes<HTMLDivElement>;
  /**
   * Rows for which this is false are laid out beside that element instead of
   * inside it, in the same place on screen: a listbox may hold only its
   * options, not the headers and buttons between them.
   */
  inList?: (item: T, index: number) => boolean;
}

// The two layers cover the whole list and let the pointer through to the
// rows, which sit at their offsets in either layer.
const LAYER_STYLE: CSSProperties = { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, pointerEvents: 'none' };

export default function VirtualList<T>({
  items, rowHeight, rowKey, renderRow, rowClassName, overscan = 400, scrollToKey, keepMountedKey, listProps, inList,
  style, onScroll, ...rest
}: VirtualListProps<T>) {
  const ref = useRef<HTMLDivElement>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [viewportHeight, setViewportHeight] = useState(0);

  const offsets = useMemo(() => {
    const next = [0];
    items.forEach((item, index) => next.push(next[index] + rowHeight(item, index)));
    return next;
  }, [items, rowHeight]);
  const latest = useRef({ items, rowKey, offsets });
  latest.current = { items, rowKey, offsets };

  useLayoutEffect(() => {
    const element = ref.current;
    if (!element) return;
    const measure = () => setViewportHeight(element.clientHeight);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  useLayoutEffect(() => {
    const element = ref.current;
    if (!element || scrollToKey === undefined) return;
    const { items: rows, rowKey: keyOf, offsets: at } = latest.current;
    const index = rows.findIndex((item, i) => keyOf(item, i) === scrollToKey);
    if (index < 0) return;
    if (at[index] < element.scrollTop) element.scrollTop = at[index];
    else if (element.clientHeight > 0 && at[index + 1] > element.scrollTop + element.clientHeight) {
      element.scrollTop = at[index + 1] - element.clientHeight;
    }
  }, [scrollToKey]);

  const total = offsets[items.length];
  const height = viewportHeight || UNMEASURED_HEIGHT;
  // A shrinking list clamps the scroll position; do not wait for the event.
  const top = Math.max(0, Math.min(scrollTop, total - height));
  let first = 0;
  let last = items.length;
  while (first < last) {
    const middle = (first + last) >> 1;
    if (offsets[middle + 1] <= top - overscan) first = middle + 1;
    else last = middle;
  }
  const listRows: ReactNode[] = [];
  const besideRows: ReactNode[] = [];
  const place = (index: number) => {
    const item = items[index];
    (inList && !inList(item, index) ? besideRows : listRows).push(
      <div
        key={rowKey(item, index)}
        className={rowClassName?.(item, index)}
        // `top`, not a transform: a transform would make each row a stacking
        // context and trap a row's popover under the rows after it.
        style={{
          position: 'absolute', top: offsets[index], left: 0, right: 0, height: offsets[index + 1] - offsets[index], pointerEvents: 'auto',
        }}
      >
        {renderRow(item, index)}
      </div>,
    );
  };
  let end = first;
  for (; end < items.length && offsets[end] < top + height + overscan; end += 1) place(end);
  if (keepMountedKey !== undefined) {
    const kept = items.findIndex((item, index) => rowKey(item, index) === keepMountedKey);
    if (kept >= 0 && (kept < first || kept >= end)) place(kept);
  }

  return (
    <div
      ref={ref}
      {...rest}
      style={{ ...style, overflowY: 'auto' }}
      onScroll={event => {
        setScrollTop(event.currentTarget.scrollTop);
        onScroll?.(event);
      }}
    >
      <div style={{ position: 'relative', height: total, flex: '0 0 auto' }}>
        <div {...listProps} style={{ ...listProps?.style, ...LAYER_STYLE }}>{listRows}</div>
        {besideRows.length > 0 && <div style={LAYER_STYLE}>{besideRows}</div>}
      </div>
    </div>
  );
}
