// Where the tabs of the scrolling strip are against what it shows. A tab's
// close button is at its end, so a tab cut at the start of the strip can show
// its close button with none of its name: such a tab cannot be closed by a
// press there. The scroll buttons move by whole tabs, so a press brings one
// tab fully into view instead of stopping inside a name.

/** A horizontal extent on screen, in pixels. */
export interface Span {
  left: number;
  right: number;
}

// Rounding of a scrolled position that lands between two pixels.
const SLACK = 0.5;

/** For each tab, whether part of it lies before the start of what the strip shows. */
export function cutAtStart(view: Span, tabs: readonly Span[]): boolean[] {
  return tabs.map(tab => tab.left < view.left - SLACK);
}

/** How wide the strip fades out at an end that has more tabs beyond it (tabs.css). */
export const EDGE_FADE = 14;
/** A press of a scroll button moves at least this far: a tab that only needs a nudge brings the next one along. */
const MIN_STEP = 32;

/**
 * How far to scroll the strip (negative: back) so that the next tab hidden
 * in `direction`, whole, in part or under the fade of that end, comes fully
 * into view, clear of the fade (`fade`, which the first and the last tab do
 * not have). When that is only a nudge, the tab after it comes in as well. A
 * tab wider than the strip is shown from its start. Zero when nothing is
 * hidden that way.
 */
export function wholeTabScroll(view: Span, tabs: readonly Span[], direction: -1 | 1, fade = 0): number {
  const step = (index: number): number => {
    const tab = tabs[index];
    if (direction < 0) return tab.left - (view.left + (index === 0 ? 0 : fade));
    return Math.min(tab.right - (view.right - (index === tabs.length - 1 ? 0 : fade)), tab.left - view.left);
  };
  if (direction < 0) {
    let index = -1;
    tabs.forEach((tab, at) => { if (tab.left < view.left + (at === 0 ? 0 : fade) - SLACK) index = at; });
    if (index < 0) return 0;
    if (-step(index) < MIN_STEP && index > 0) index -= 1;
    return Math.min(0, step(index));
  }
  let index = tabs.findIndex((tab, at) => tab.right > view.right - (at === tabs.length - 1 ? 0 : fade) + SLACK);
  if (index < 0) return 0;
  if (step(index) < MIN_STEP && index < tabs.length - 1) index += 1;
  return Math.max(0, step(index));
}

/**
 * How far to scroll the strip so that tab `index` lies wholly in view, clear
 * of the fades: its end first, where the caret of a rename is.
 */
export function revealTab(view: Span, tabs: readonly Span[], index: number, fade = 0): number {
  const tab = tabs[index];
  if (!tab) return 0;
  const right = view.right - (index === tabs.length - 1 ? 0 : fade);
  const left = view.left + (index === 0 ? 0 : fade);
  if (tab.right > right + SLACK) return tab.right - right;
  if (tab.left < left - SLACK) return tab.left - left;
  return 0;
}
