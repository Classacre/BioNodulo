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

/**
 * How far to scroll the strip (negative: back) so that the next tab hidden
 * in `direction`, whole or in part, comes fully into view at that edge. A tab
 * wider than the strip is shown from its start. Zero when nothing is hidden
 * that way.
 */
export function wholeTabScroll(view: Span, tabs: readonly Span[], direction: -1 | 1): number {
  if (direction < 0) {
    const before = tabs.filter(tab => tab.left < view.left - SLACK);
    const tab = before[before.length - 1];
    return tab ? tab.left - view.left : 0;
  }
  const tab = tabs.find(candidate => candidate.right > view.right + SLACK);
  return tab ? Math.min(tab.right - view.right, tab.left - view.left) : 0;
}
