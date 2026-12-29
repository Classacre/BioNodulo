// Quick Add's place on the canvas: the search itself loads on first use
// (features/nodeSearch/searchesOnFirstUse.ts), a box that keeps what is typed
// stands in while it does.
import '../../styles/ux/quick-add.css';
import { useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useAtomValue } from 'jotai';
import { useReactFlow } from '@xyflow/react';
import { useTranslation } from 'react-i18next';
import { useNodeSearches } from '../../features/nodeSearch/searchesOnFirstUse';
import { closeQuickAdd, quickAddAtom, quickAddPosition, type QuickAddState } from '../../features/canvasInput/quickAdd';
import { nothingTyped, PendingSearch, usePendingShown, type TypedAhead } from '../ui/PendingSearch';
import { canvasArea, EDGE_ROOM, MAX_HEIGHT, useQuickAddLeft, WIDTH, type QuickAddProps } from './quickAddFrame';

function PendingQuickAdd({ request, hostRef, typed, onComposing }: Pick<QuickAddProps, 'hostRef'> & {
  request: QuickAddState; typed: TypedAhead; onComposing: (on: boolean) => void;
}) {
  const { t } = useTranslation();
  const rf = useReactFlow();
  const shown = usePendingShown(typed);
  const ref = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  useLayoutEffect(() => { inputRef.current?.focus({ preventScroll: true }); }, []);
  const onBlur = useQuickAddLeft(ref);
  const anchor = request.screen ?? rf.flowToScreenPosition(request.flow);
  // On the side of the pointer where the search with a full list goes.
  const [place, setPlace] = useState<{ x: number; y: number }>(anchor);
  useLayoutEffect(() => {
    const { area, covers } = canvasArea(hostRef.current);
    const height = Math.min(MAX_HEIGHT, Math.max(0, area.bottom - area.top - EDGE_ROOM));
    const at = quickAddPosition({ x: anchor.x, y: anchor.y }, { width: WIDTH, height }, area, covers);
    // Above the pointer the search ends beside it, so this box, a single line, does too.
    const above = at.y + at.height <= anchor.y;
    setPlace({ x: at.x, y: above ? at.y + at.height - (ref.current?.offsetHeight ?? 0) : at.y });
  }, [anchor.x, anchor.y, hostRef]);
  return (
    <div
      ref={ref} className={shown ? 'quick-add' : 'quick-add is-pending'}
      role="dialog" aria-label={t('quickAdd.title')} data-overlay="true"
      style={{ left: place.x, top: place.y, width: WIDTH }}
      onBlur={onBlur}
      onKeyDown={event => {
        event.stopPropagation();
        if (event.nativeEvent.isComposing || (event.key !== 'Escape' && event.key !== 'Tab')) return;
        event.preventDefault();
        if (event.key === 'Escape') closeQuickAdd();
      }}
    >
      <PendingSearch
        inputRef={inputRef} typed={typed} label={t('quickAdd.searchAria')} placeholder={t('quickAdd.placeholder')}
        className="quick-add-search" inputClass="quick-add-input" iconSize={14} onComposing={onComposing}
      />
    </div>
  );
}

function OpenQuickAdd(props: QuickAddProps & { request: QuickAddState }) {
  const searches = useNodeSearches(closeQuickAdd);
  const [typed] = useState(nothingTyped);
  const [composing, setComposing] = useState(false);
  return searches && !composing
    ? <searches.QuickAddPopover {...props} typed={typed} />
    : <PendingQuickAdd request={props.request} hostRef={props.hostRef} typed={typed} onComposing={setComposing} />;
}

export default function QuickAdd(props: QuickAddProps) {
  const request = useAtomValue(quickAddAtom);
  if (!request || typeof document === 'undefined') return null;
  return createPortal(<OpenQuickAdd key={request.id} {...props} request={request} />, document.body);
}
