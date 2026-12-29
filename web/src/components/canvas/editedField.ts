// The field of a node that has the keyboard: what the view, the overlays and
// the selection toolbar keep in sight and clear while it is typed in.

const FIELD = 'input, textarea, select, [contenteditable="true"]';

/** The field of a node (a parameter, a title) that has the keyboard on this canvas, if one does. */
export function editedField(host: HTMLElement | null): HTMLElement | null {
  const active = document.activeElement;
  if (!host || !(active instanceof HTMLElement) || !host.contains(active) || !active.matches(FIELD)) return null;
  return active.closest('.react-flow__node') ? active : null;
}

/** The node whose field has the keyboard on this canvas, if one does. */
export function editedNodeId(host: HTMLElement | null): string | null {
  return editedField(host)?.closest<HTMLElement>('.react-flow__node')?.dataset.id ?? null;
}
