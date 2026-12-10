// A tab scrolled partly out at the start of the strip shows its close button
// with none of its name. That tab cannot be closed by a press there, and the
// scroll buttons move by whole tabs.
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import WorkflowTabs, { type WorkflowTab } from '../components/layout/WorkflowTabs';
import { cutAtStart, revealTab, wholeTabScroll, type Span } from '../components/layout/tabStrip';
import { SAVED } from '../features/workflow/saveState';
import { setLanguage } from '../i18n';

const VIEW: Span = { left: 100, right: 700 };
const TAB_WIDTH = 120;
const GAP = 2;
const COUNT = 12;
// Where the strip is scrolled to; jsdom lays nothing out, so the layout is told.
let scrolled = 0;
const scrollCalls: number[] = [];

const tabSpan = (index: number): Span => {
  const left = VIEW.left - scrolled + index * (TAB_WIDTH + GAP);
  return { left, right: left + TAB_WIDTH };
};
const rect = (span: Span) => ({ ...span, x: span.left, y: 0, top: 0, bottom: 30, width: span.right - span.left, height: 30, toJSON: () => span }) as DOMRect;

beforeEach(async () => {
  await setLanguage('en');
  scrolled = 0;
  scrollCalls.length = 0;
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
    if (this.classList.contains('workflow-tabs-strip')) return rect(VIEW);
    if (this.classList.contains('wf-tab') && this.parentElement?.classList.contains('workflow-tabs-strip')) {
      return rect(tabSpan([...this.parentElement.children].indexOf(this)));
    }
    return rect({ left: 0, right: 0 });
  });
  vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockReturnValue(COUNT * (TAB_WIDTH + GAP));
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(VIEW.right - VIEW.left);
  vi.spyOn(HTMLElement.prototype, 'scrollLeft', 'get').mockImplementation(() => scrolled);
  HTMLElement.prototype.scrollBy = function scrollBy(options?: ScrollToOptions | number) {
    if (typeof options === 'object') scrollCalls.push(options.left ?? 0);
  } as HTMLElement['scrollBy'];
});

afterEach(() => {
  vi.restoreAllMocks();
});

const tabs: WorkflowTab[] = Array.from({ length: COUNT }, (_, index) => ({ id: `wf-${index}`, name: `Workflow ${index + 1}`, save: SAVED }));

function renderStrip(active = COUNT - 1) {
  const handlers = { onChange: vi.fn(), onClose: vi.fn(), onCloseMany: vi.fn(), onAdd: vi.fn() };
  const view = render(<WorkflowTabs tabs={tabs} active={active} {...handlers} />);
  return { ...view, ...handlers };
}

function scrollTo(container: HTMLElement, position: number) {
  scrolled = position;
  act(() => { fireEvent.scroll(container.querySelector('.workflow-tabs-strip')!); });
}

describe('where the tabs are against the strip', () => {
  it('marks a tab whose start is before the strip, also one entirely before it', () => {
    expect(cutAtStart(VIEW, [{ left: 40, right: 160 }, { left: 162, right: 282 }, { left: -100, right: 20 }]))
      .toEqual([true, false, true]);
    // Half a pixel of rounding is not a cut.
    expect(cutAtStart(VIEW, [{ left: 99.6, right: 219.6 }])).toEqual([false]);
  });

  it('scrolls back to the start of the nearest tab before the strip, forward to the end of the next one after it', () => {
    const spans = [{ left: 40, right: 160 }, { left: 162, right: 282 }, { left: 650, right: 770 }];
    expect(wholeTabScroll(VIEW, spans, -1)).toBe(-60);
    expect(wholeTabScroll(VIEW, spans, 1)).toBe(70);
    // A tab wider than the strip is shown from its start.
    expect(wholeTabScroll(VIEW, [{ left: 650, right: 1400 }], 1)).toBe(550);
    expect(wholeTabScroll(VIEW, [{ left: 100, right: 220 }], -1)).toBe(0);
    expect(wholeTabScroll(VIEW, [{ left: 100, right: 220 }], 1)).toBe(0);
  });

  it('brings a tab clear of the fade of the end it scrolls to, and a nudge brings the next tab along', () => {
    const spans = [{ left: 100, right: 220 }, { left: 222, right: 342 }, { left: 580, right: 690 }, { left: 692, right: 812 }];
    // The third tab ends 10 px inside the strip but under its 14 px fade: 4 px would bring it out, too little
    // for a press; the fourth, the last, has no fade after it.
    expect(wholeTabScroll(VIEW, spans, 1, 14)).toBe(812 - 700);
    expect(wholeTabScroll(VIEW, spans.slice(0, 3), 1, 14)).toBe(0);
    // Back: the second tab lies 8 px under the start's fade, a nudge, so the first comes in whole
    // (it has no fade before it).
    expect(wholeTabScroll(VIEW, [{ left: -30, right: 90 }, { left: 92, right: 212 }], -1, 14)).toBe(-130);
    expect(wholeTabScroll(VIEW, [{ left: -30, right: 90 }, { left: 40, right: 160 }, { left: 162, right: 282 }], -1, 14)).toBe(-74);
  });

  it('keeps a tab being renamed wholly in view, its end first, clear of the fades', () => {
    const spans = [{ left: 100, right: 220 }, { left: 600, right: 760 }, { left: 762, right: 900 }];
    expect(revealTab(VIEW, spans, 1, 14)).toBe(760 - 686);
    expect(revealTab(VIEW, spans, 2, 14)).toBe(200);
    expect(revealTab(VIEW, spans, 0, 14)).toBe(0);
    expect(revealTab(VIEW, [{ left: 50, right: 98 }, { left: 104, right: 200 }], 1, 14)).toBe(-10);
  });
});

describe('a tab cut at the start of the strip', () => {
  it('cannot be closed by a press on the close button that shows without its name', () => {
    const { container, onClose } = renderStrip();
    // The first tab is scrolled 60 px out: only its end (and close button) shows.
    scrollTo(container, 60);
    const first = screen.getByRole('button', { name: 'Close Workflow 1' });
    expect(first.closest('.wf-tab')).toHaveAttribute('data-cut', 'start');
    expect(first).toBeDisabled();
    fireEvent.click(first);
    // A middle click on what shows of it does not close it either.
    fireEvent.mouseDown(first.closest('.wf-tab')!, { button: 1 });
    expect(onClose).not.toHaveBeenCalled();

    // A tab whose name is in view closes as before.
    const second = screen.getByRole('button', { name: 'Close Workflow 2' });
    expect(second.closest('.wf-tab')).not.toHaveAttribute('data-cut');
    fireEvent.click(second);
    expect(onClose).toHaveBeenCalledWith(1);
  });

  it('can be closed again once the strip shows its name', () => {
    const { container, onClose } = renderStrip();
    scrollTo(container, 60);
    expect(screen.getByRole('button', { name: 'Close Workflow 1' })).toBeDisabled();
    scrollTo(container, 0);
    const first = screen.getByRole('button', { name: 'Close Workflow 1' });
    expect(first).toBeEnabled();
    fireEvent.click(first);
    expect(onClose).toHaveBeenCalledWith(0);
  });
});

describe('the scroll buttons', () => {
  it('move by whole tabs and stay in place, the one with nothing more on its side disabled', () => {
    const { container } = renderStrip(0);
    const left = screen.getByRole('button', { name: 'Scroll tabs left' });
    const right = screen.getByRole('button', { name: 'Scroll tabs right' });
    // At the start there is nothing more to the left: the button stays, disabled, so the strip keeps its width.
    expect(left).toBeDisabled();
    expect(right).toBeEnabled();
    fireEvent.click(right);
    // Tab 5 ends at 100 + 5 * 122 - 2 = 708, eight pixels past the strip: a press that moved
    // only that far would seem to do nothing, so tab 6 comes in as well, clear of the 14 px
    // fade of the strip's end: 830 - (700 - 14).
    expect(scrollCalls).toEqual([144]);

    scrollTo(container, 60);
    expect(left).toBeEnabled();
    fireEvent.click(left);
    // Back to the start of the first tab, not 160 px into the middle of a name.
    expect(scrollCalls).toEqual([144, -60]);

    scrollTo(container, COUNT * (TAB_WIDTH + GAP) - (VIEW.right - VIEW.left));
    expect(right).toBeDisabled();
    expect(left).toBeEnabled();
  });

  it('are not there when every tab fits', () => {
    vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockReturnValue(400);
    renderStrip(0);
    expect(screen.queryByRole('button', { name: 'Scroll tabs left' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Scroll tabs right' })).toBeNull();
  });
});
