import { fireEvent, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import VirtualList from '../components/ui/VirtualList';

interface Row { id: number; header: boolean }

const rows = (count: number): Row[] => Array.from({ length: count }, (_, id) => ({ id, header: id % 50 === 0 }));
const rowHeight = (row: Row) => (row.header ? 30 : 20);
const rowKey = (row: Row) => String(row.id);
const renderRow = (row: Row) => <span data-row={row.id}>{row.header ? `Header ${row.id}` : `Row ${row.id}`}</span>;

// jsdom does no layout: give the list a 200 px viewport.
const clientHeight = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'clientHeight');
beforeEach(() => {
  Object.defineProperty(HTMLElement.prototype, 'clientHeight', {
    configurable: true,
    get(this: HTMLElement) { return this.classList.contains('list') ? 200 : 0; },
  });
});
afterEach(() => {
  if (clientHeight) Object.defineProperty(HTMLElement.prototype, 'clientHeight', clientHeight);
});

function list(items: Row[], extra: { scrollToKey?: string; keepMountedKey?: string } = {}) {
  return <VirtualList className="list" items={items} rowHeight={rowHeight} rowKey={rowKey} renderRow={renderRow}
    overscan={100} {...extra} />;
}

const mounted = (container: HTMLElement) => [...container.querySelectorAll<HTMLElement>('[data-row]')]
  .map(element => Number(element.dataset.row));

function scrollTo(container: HTMLElement, top: number) {
  const element = container.querySelector<HTMLElement>('.list')!;
  element.scrollTop = top;
  fireEvent.scroll(element);
}

describe('VirtualList', () => {
  it('mounts a screenful of rows however long the list is', () => {
    const long = render(list(rows(10_000)));
    const screenful = mounted(long.container).length;
    long.unmount();

    // 200 px of viewport plus 100 px of overscan below it, 20 px rows.
    expect(screenful).toBeLessThanOrEqual(20);
    expect(screenful).toBeGreaterThanOrEqual(10);
    const longer = render(list(rows(100_000)));
    expect(mounted(longer.container)).toHaveLength(screenful);
  });

  it('sizes its content to every row and places rows by their offsets', () => {
    const view = render(list(rows(100)));
    const content = view.container.querySelector<HTMLElement>('.list > div')!;
    // Two 30 px headers and 98 rows of 20 px.
    expect(content.style.height).toBe(`${2 * 30 + 98 * 20}px`);
    const second = view.container.querySelector('[data-row="1"]')!.parentElement!;
    expect(second.style.top).toBe('30px');
    expect(second.style.height).toBe('20px');
  });

  it('follows the scroll position', () => {
    const view = render(list(rows(1_000)));
    scrollTo(view.container, 5_000);

    const ids = mounted(view.container);
    expect(ids).not.toContain(0);
    // Row 250 starts at 5 x 30 + 245 x 20 = 5050 px, inside the viewport.
    expect(ids).toContain(250);
    expect(ids.length).toBeLessThanOrEqual(25);
  });

  it('keeps showing rows when the list shrinks below the scroll position', () => {
    const view = render(list(rows(1_000)));
    scrollTo(view.container, 15_000);
    view.rerender(list(rows(30)));

    const ids = mounted(view.container);
    expect(ids).toContain(29);
    expect(ids.length).toBeGreaterThan(0);
  });

  it('scrolls a requested row into view, as little as possible, when its key changes', () => {
    const view = render(list(rows(1_000)));
    const element = view.container.querySelector<HTMLElement>('.list')!;

    view.rerender(list(rows(1_000), { scrollToKey: '100' }));
    // Row 100 ends at 3 x 30 + 98 x 20 = 2050 px; aligned to the bottom edge.
    expect(element.scrollTop).toBe(2050 - 200);

    view.rerender(list(rows(1_000), { scrollToKey: '99' }));
    expect(element.scrollTop).toBe(2050 - 200);

    view.rerender(list(rows(1_000), { scrollToKey: '2' }));
    expect(element.scrollTop).toBe(30 + 20);
  });

  it('keeps a requested row mounted while the window is scrolled away from it', () => {
    const view = render(list(rows(1_000), { keepMountedKey: '1' }));
    scrollTo(view.container, 10_000);

    const ids = mounted(view.container);
    expect(ids).toContain(1);
    expect(ids).toContain(500);
    expect(view.container.querySelector('[data-row="1"]')!.parentElement!.style.top).toBe('30px');
  });

  it('puts the rows inList accepts inside the list element and the others beside it, in their places', () => {
    const view = render(<VirtualList className="list" items={rows(100)} rowHeight={rowHeight} rowKey={rowKey}
      renderRow={renderRow} listProps={{ role: 'listbox', 'aria-label': 'Rows' }} inList={row => !row.header} />);
    const listbox = view.getByRole('listbox', { name: 'Rows' });

    expect(listbox.querySelector('[data-row="0"]')).toBeNull();
    expect(listbox.querySelector('[data-row="1"]')).not.toBeNull();
    const header = view.container.querySelector('[data-row="0"]')!.parentElement!;
    expect(header.style.top).toBe('0px');
    expect(listbox.querySelector('[data-row="1"]')!.parentElement!.style.top).toBe('30px');
  });

  it('keeps its scroll position when the list changes around the same key', () => {
    const view = render(list(rows(1_000), { scrollToKey: '2' }));
    const element = view.container.querySelector<HTMLElement>('.list')!;
    scrollTo(view.container, 3_000);

    view.rerender(list(rows(900), { scrollToKey: '2' }));
    expect(element.scrollTop).toBe(3_000);
  });
});
