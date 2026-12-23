// Where the selection toolbar goes (SelectionToolbar.tsx). Loaded once the
// canvas is on screen, not with the editor: the toolbar waits for it.
import { FRAME_HEADER } from '../../features/layout/canvasOverlayRule';
import { freeArea, measureCanvasCover, overlaps as boxesOverlap } from '../../utils/canvasFreeArea';
import { editedField } from './editedField';
import type { PopoverAnchor } from './popoverPlacement';

const clamp = (value: number, low: number, high: number) => Math.min(Math.max(low, value), high);
const overlaps = (a: PopoverAnchor, b: PopoverAnchor) => boxesOverlap(
  { x: a.left, y: a.top, width: a.right - a.left, height: a.bottom - a.top },
  { x: b.left, y: b.top, width: b.right - b.left, height: b.bottom - b.top },
);

/** Space kept between the selection toolbar and the canvas's edges. */
const TOOLBAR_MARGIN = 4;

/** How the selection toolbar moves from where React Flow puts it (centred above the selection), or that it hides. */
export interface ToolbarShift {
  dx: number;
  dy: number;
  hidden: boolean;
}

/**
 * Where the selection toolbar goes, all boxes in the same pixels: `placed`
 * is where React Flow puts it, centred above the selection (`selection`)
 * with a gap. It stays inside `area` (the canvas less the panels over it, so
 * neither the tab bar nor the rail cuts it): moved sideways to fit, and below
 * the selection when there is no room above. Where one of those two places
 * lies on `corners` (the zoom buttons, the minimap) it may also step sideways
 * past them while it still stands over the selection. It never lies over
 * `fields` (a field being typed in): it takes another place, else hides. Of
 * the places left it takes the first that lies on no other node
 * (`obstacles`), no corner overlay and no mark (a frame's title, a node's
 * comment badge); else the first on no node or corner overlay, as covering a
 * title or a badge does less harm than covering another node's fields; else
 * the first on no mark; else the first.
 */
export function toolbarPlacement(
  placed: PopoverAnchor,
  selection: PopoverAnchor,
  area: PopoverAnchor,
  fields: readonly PopoverAnchor[] = [],
  marks: readonly PopoverAnchor[] = [],
  obstacles: readonly PopoverAnchor[] = [],
  corners: readonly PopoverAnchor[] = [],
): ToolbarShift {
  const width = placed.right - placed.left;
  const height = placed.bottom - placed.top;
  const gap = Math.max(0, selection.top - placed.bottom);
  const left = clamp(placed.left, area.left + TOOLBAR_MARGIN, Math.max(area.left + TOOLBAR_MARGIN, area.right - TOOLBAR_MARGIN - width));
  const at = (top: number, from = left): PopoverAnchor => ({ left: from, top, right: from + width, bottom: top + height });
  const above = at(placed.top);
  const below = at(selection.bottom + gap);
  const inside = (box: PopoverAnchor) => box.top >= area.top + TOOLBAR_MARGIN && box.bottom <= area.bottom - TOOLBAR_MARGIN;
  const middle = (area.left + area.right) / 2;
  // Just past a corner overlay, away from its side of the canvas, while still over the selection.
  const sideways = (box: PopoverAnchor) => corners.filter(corner => overlaps(box, corner)).map(corner => {
    const from = (corner.left + corner.right) / 2 < middle ? corner.right + TOOLBAR_MARGIN : corner.left - TOOLBAR_MARGIN - width;
    return at(box.top, from);
  }).filter(moved => moved.left >= area.left + TOOLBAR_MARGIN && moved.right <= area.right - TOOLBAR_MARGIN
    && moved.left < selection.right && moved.right > selection.left);
  const places = [above, below].filter(inside);
  const candidates = [...places, ...places.flatMap(sideways)];
  const free = candidates.filter(box => !fields.some(field => overlaps(box, field)));
  const blocked = [...obstacles, ...corners];
  const offNodes = (box: PopoverAnchor) => !blocked.some(obstacle => overlaps(box, obstacle));
  const offMarks = (box: PopoverAnchor) => !marks.some(mark => overlaps(box, mark));
  const chosen = free.find(box => offNodes(box) && offMarks(box)) ?? free.find(offNodes) ?? free.find(offMarks) ?? free[0];
  if (chosen) return { dx: chosen.left - placed.left, dy: chosen.top - placed.top, hidden: false };
  if (places.length > 0) return { dx: 0, dy: 0, hidden: true };
  // No room above or below (a selection as tall as the canvas): along its top inside the canvas.
  const top = clamp(placed.top, area.top + TOOLBAR_MARGIN, Math.max(area.top + TOOLBAR_MARGIN, area.bottom - TOOLBAR_MARGIN - height));
  const box = at(top);
  if (fields.some(field => overlaps(box, field))) return { dx: 0, dy: 0, hidden: true };
  return { dx: box.left - placed.left, dy: box.top - placed.top, hidden: false };
}

/**
 * Moves the toolbar element React Flow placed (`toolbar`, over the nodes
 * `ids`) where toolbarPlacement says, by its CSS translate, or hides it.
 */
export function placeToolbar(toolbar: HTMLElement, ids: readonly string[]): void {
  const host = toolbar.closest<HTMLElement>('.workflow-canvas-host');
  toolbar.style.translate = '';
  toolbar.style.visibility = '';
  if (!host) return;
  const canvas = host.getBoundingClientRect();
  const local = (rect: DOMRect): PopoverAnchor => ({
    left: rect.left - canvas.left, top: rect.top - canvas.top, right: rect.right - canvas.left, bottom: rect.bottom - canvas.top,
  });
  const nodes = ids
    .map(id => host.querySelector(`.react-flow__node[data-id="${CSS.escape(id)}"]`)?.getBoundingClientRect())
    .filter((rect): rect is DOMRect => Boolean(rect && rect.width > 0))
    .map(local);
  if (nodes.length === 0) return;
  const selection = {
    left: Math.min(...nodes.map(box => box.left)), top: Math.min(...nodes.map(box => box.top)),
    right: Math.max(...nodes.map(box => box.right)), bottom: Math.max(...nodes.map(box => box.bottom)),
  };
  const cover = measureCanvasCover(host);
  const { edges } = cover;
  const area = { left: edges.left, top: 0, right: canvas.width - edges.right, bottom: canvas.height };
  const field = editedField(host);
  const marks = Array.from(host.querySelectorAll('.bio-group-node-label, .collab-comment-pin'), element => local(element.getBoundingClientRect()));
  // The other nodes, a frame by its header; not a frame around the selection (or the one just made from it).
  const inSelection = new Set(ids);
  const others = Array.from(host.querySelectorAll<HTMLElement>('.react-flow__node'))
    .filter(element => !inSelection.has(element.dataset.id ?? ''))
    .map(element => ({ frame: element.classList.contains('react-flow__node-group'), box: local(element.getBoundingClientRect()) }))
    .filter(({ frame, box }) => box.right > box.left && !(frame && box.left <= selection.left && box.top <= selection.top
      && box.right >= selection.right && box.bottom >= selection.bottom))
    .map(({ frame, box }) => (frame ? { ...box, bottom: Math.min(box.bottom, box.top + FRAME_HEADER) } : box));
  const corners = freeArea(cover).obstacles.map(corner => ({ left: corner.x, top: corner.y, right: corner.x + corner.width, bottom: corner.y + corner.height }));
  const shift = toolbarPlacement(local(toolbar.getBoundingClientRect()), selection, area, field ? [local(field.getBoundingClientRect())] : [], marks, others, corners);
  toolbar.style.translate = shift.dx || shift.dy ? `${shift.dx}px ${shift.dy}px` : '';
  toolbar.style.visibility = shift.hidden ? 'hidden' : '';
}
