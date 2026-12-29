// What the canvas shows about links besides the links themselves. While a
// link is drawn: which ports it fits (the others are dimmed, though types stay
// advice and a dimmed port still takes it), the connection points of every
// parameter, and the colour of the type the link carries. While links are
// hidden: a chip that says so and shows them again.
//
// The drag is followed through one subscription that changes only when a drag
// starts or ends, and the ports are marked through the DOM, so no node
// re-renders during a drag. The marks are attributes, not classes: React
// rewrites a handle's class whenever its connection state changes.
import '../../styles/ux/ports.css';
import { useLayoutEffect, useRef, type RefObject } from 'react';
import { Panel, useConnection, type ConnectionState } from '@xyflow/react';
import { useTranslation } from 'react-i18next';
import { useCommand } from '../../commands/useCommand';
import { typesCompatible } from '../../utils/typeCompat';
import { typeColor } from '../../utils/typeColors';
import type { LinkAttempt, Refusal } from './connectionRules';

type HandleType = 'source' | 'target';

interface ConnectionFeedbackProps {
  hostRef: RefObject<HTMLElement | null>;
  /** Why a link between two ports would be refused, or null (useConnections). */
  explain: (attempt: LinkAttempt) => Refusal | null;
  linksHidden: boolean;
}

// The port a link is drawn from, as one string: '' while none is.
function dragOrigin(state: ConnectionState): string {
  const from = state.inProgress ? state.fromHandle : null;
  return from ? JSON.stringify([from.type, from.nodeId, from.id ?? '']) : '';
}

/**
 * Marks the canvas for a link drawn from one port: data-drag-dir and
 * data-drag-type on the host, the type's colour as --bio-drag-color, and
 * data-port-dim on every port the link does not fit. Returns the undo.
 */
export function markDrag(
  host: HTMLElement,
  from: { type: HandleType; nodeId: string; id: string },
  explain: (attempt: LinkAttempt) => Refusal | null,
): () => void {
  const fromHandle = Array.from(host.querySelectorAll<HTMLElement>(`.react-flow__handle.${from.type}`))
    .find(handle => handle.dataset.nodeid === from.nodeId && handle.dataset.handleid === from.id);
  const dataType = fromHandle?.dataset.type ?? '';
  host.dataset.dragDir = from.type;
  host.dataset.dragType = dataType;
  host.style.setProperty('--bio-drag-color', typeColor(dataType));
  const dimmed: HTMLElement[] = [];
  for (const handle of host.querySelectorAll<HTMLElement>('.react-flow__handle[data-port]')) {
    if (handle === fromHandle) continue;
    const toType: HandleType = handle.classList.contains('source') ? 'source' : 'target';
    const type = handle.dataset.type ?? '';
    const fits = toType !== from.type
      && (from.type === 'source' ? typesCompatible(dataType, type) : typesCompatible(type, dataType))
      && explain({ fromNode: from.nodeId, fromType: from.type, toNode: handle.dataset.nodeid ?? '', toType }) === null;
    if (!fits) {
      handle.setAttribute('data-port-dim', '');
      dimmed.push(handle);
    }
  }
  return () => {
    for (const handle of dimmed) handle.removeAttribute('data-port-dim');
    delete host.dataset.dragDir;
    delete host.dataset.dragType;
    host.style.removeProperty('--bio-drag-color');
  };
}

function LinksHiddenChip() {
  const { t } = useTranslation();
  const toggleLinks = useCommand('view.toggleLinks');
  return (
    <Panel position="top-left" className="links-hidden-panel">
      <div className="links-hidden-chip" role="status">
        <span>{t('canvas.linksHidden.label')}</span>
        <button type="button" onClick={() => { void toggleLinks.run(); }}>{t('canvas.linksHidden.show')}</button>
      </div>
    </Panel>
  );
}

export default function ConnectionFeedback({ hostRef, explain, linksHidden }: ConnectionFeedbackProps) {
  const origin = useConnection(dragOrigin);
  // Read when a drag starts: the rules of that moment, without restarting the
  // marking when the edges change under the drag.
  const explainRef = useRef(explain);
  explainRef.current = explain;
  useLayoutEffect(() => {
    const host = hostRef.current;
    if (!host || !origin) return;
    const [type, nodeId, id] = JSON.parse(origin) as [HandleType, string, string];
    return markDrag(host, { type, nodeId, id }, attempt => explainRef.current(attempt));
  }, [hostRef, origin]);
  return linksHidden ? <LinksHiddenChip /> : null;
}
