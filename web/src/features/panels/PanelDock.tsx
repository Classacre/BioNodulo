// Shows the open panels: docked against the left or right edge of the canvas,
// floating over it, or as a dialog. Every docked and floating panel is one
// keyed child of the same list, so moving a panel between the sides or
// floating it keeps what the panel holds (a search, an open folder, a draft).

import { Suspense, useCallback, useMemo, useState, type CSSProperties, type KeyboardEvent as ReactKeyboardEvent } from 'react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import ConsolePanelSlot from '../../components/layout/ConsolePanelSlot';
import ErrorBoundary from '../../components/layout/ErrorBoundary';
import Icon from '../../components/ui/Icon';
import { Spinner } from '../../components/ui/Spinner';
import { consoleOpenAtom, floatingPanelsAtom, focusModeAtom, panelWidthsAtom, type FloatingPosition } from '../../state/layoutAtoms';
import { consoleHidesRailPanel } from '../../utils/panelLayout';
import {
  PANEL_MIN_WIDTH,
  closePanel,
  openPanel,
  setFloatingPanel,
  setPanelSide,
  setPanelWidth,
  toggleFloatingPanel,
  togglePanelSide,
} from '../layout/layoutActions';
import { DEFAULT_PANEL_WIDTH, shellLayoutAtom } from '../layout/shellLayout';
import { getPanel, type PanelFrame, type PanelHostContext, type PanelId } from './panelRegistry';

/** The keyboard resize handle's End key; dragging may go wider. */
const PANEL_KEYBOARD_MAX_WIDTH = 560;
/** Width of the hot zones along each window edge that dock a dragged panel. */
const DOCK_ZONE_WIDTH = 80;

type DockZone = 'left' | 'right' | null;

function dockZone(clientX: number): DockZone {
  if (clientX < DOCK_ZONE_WIDTH) return 'left';
  if (clientX > window.innerWidth - DOCK_ZONE_WIDTH) return 'right';
  return null;
}

function panelFrame(id: PanelId): PanelFrame {
  return { close: () => closePanel(id), open: openPanel };
}

// A panel shown as a dialog has no slot to show its failure in: the failure
// is a dialog of its own that closes the panel.
function PanelContent({ id, host, asDialog = false }: { id: PanelId; host: PanelHostContext; asDialog?: boolean }) {
  const frame = useMemo(() => panelFrame(id), [id]);
  return (
    <ErrorBoundary name={id} variant={asDialog ? 'overlay' : 'inline'} onClose={asDialog ? frame.close : undefined}>
      {getPanel(id).render(host, frame)}
    </ErrorBoundary>
  );
}

function startPanelResize(id: PanelId, startClientX: number, startWidth: number, isRight: boolean) {
  const sign = isRight ? -1 : 1;
  const onMove = (event: MouseEvent | TouchEvent) => {
    const clientX = 'touches' in event ? event.touches[0]?.clientX ?? startClientX : event.clientX;
    setPanelWidth(id, startWidth + sign * (clientX - startClientX));
  };
  const onUp = () => {
    window.removeEventListener('mousemove', onMove);
    window.removeEventListener('mouseup', onUp);
    window.removeEventListener('touchmove', onMove);
    window.removeEventListener('touchend', onUp);
    window.removeEventListener('touchcancel', onUp);
  };
  window.addEventListener('mousemove', onMove);
  window.addEventListener('mouseup', onUp);
  window.addEventListener('touchmove', onMove, { passive: true });
  window.addEventListener('touchend', onUp);
  window.addEventListener('touchcancel', onUp);
}

// The resize handle can be focused; arrow keys nudge the width the user set
// by one snap grid step (four with Shift), Home and End jump to the narrowest
// and widest.
function handlePanelResizeKey(id: PanelId, width: number, isRight: boolean, event: ReactKeyboardEvent) {
  const step = event.shiftKey ? 64 : 16;
  let next: number;
  if (event.key === 'ArrowLeft') next = width + (isRight ? step : -step);
  else if (event.key === 'ArrowRight') next = width + (isRight ? -step : step);
  else if (event.key === 'Home') next = PANEL_MIN_WIDTH;
  else if (event.key === 'End') next = PANEL_KEYBOARD_MAX_WIDTH;
  else return;
  event.preventDefault();
  setPanelWidth(id, next);
}

interface DockFrameProps {
  id: PanelId;
  host: PanelHostContext;
  /** Where the frame sits and how wide it is. */
  style: CSSProperties;
  width: number;
  /** The width the user set, which the resize keys step from. */
  storedWidth: number;
  isRight: boolean;
  /** Where a floating panel sits; undefined while it is docked. */
  floating: FloatingPosition | undefined;
  suspended: boolean;
  dragging: boolean;
  onDragStart(id: PanelId, clientX: number, clientY: number, origin: FloatingPosition): void;
}

function DockFrame({ id, host, style, width, storedWidth, isRight, floating, suspended, dragging, onDragStart }: DockFrameProps) {
  const { t } = useTranslation();
  const label = t(getPanel(id).titleKey);
  return (
    <ConsolePanelSlot suspended={suspended}>
      <div
        className={`rail-panel-wrap ${floating ? 'floating' : ''} ${isRight ? 'docked-right' : ''} ${dragging ? 'is-dragging' : ''}`}
        style={style}
      >
        {floating && (
          <div
            className="rail-panel-drag-handle"
            onMouseDown={event => onDragStart(id, event.clientX, event.clientY, floating)}
            role="presentation"
          />
        )}
        {/* Toolbar and content share one Suspense boundary so the float and
            dock buttons do not show before the panel's code has loaded. */}
        <Suspense fallback={<div className="panel-suspense-fallback"><Spinner size="lg" label={t('panels.loadingPanel', { name: label })} /></div>}>
          <div className="rail-panel-toolbar">
            {!floating && (
              <button
                className="rail-panel-dock-side"
                onClick={() => togglePanelSide(id)}
                title={isRight ? t('panels.dockToLeftSide') : t('panels.dockToRightSide')}
                aria-label={isRight ? t('panels.moveToLeftSide') : t('panels.moveToRightSide')}
                type="button"
              >
                <Icon name={isRight ? 'chevronLeft' : 'chevronRight'} size={13} />
              </button>
            )}
            <button
              className="rail-panel-float"
              onClick={() => toggleFloatingPanel(id)}
              title={floating ? t('panels.dockPanel') : t('panels.floatPanel')}
              type="button"
            >
              <Icon name={floating ? 'dockPanel' : 'floatPanel'} size={13} />
            </button>
          </div>
          <PanelContent id={id} host={host} />
        </Suspense>
        <div
          className={`rail-panel-resizer ${isRight ? 'on-left' : ''}`}
          role="separator"
          aria-label={t('panels.resizePanel', { name: label })}
          aria-orientation="vertical"
          aria-valuenow={width}
          aria-valuemin={PANEL_MIN_WIDTH}
          aria-valuemax={PANEL_KEYBOARD_MAX_WIDTH}
          tabIndex={0}
          onMouseDown={event => startPanelResize(id, event.clientX, width, isRight)}
          onTouchStart={event => {
            const touch = event.touches[0];
            if (touch) startPanelResize(id, touch.clientX, width, isRight);
          }}
          onKeyDown={event => handlePanelResizeKey(id, storedWidth, isRight, event)}
        />
      </div>
    </ConsolePanelSlot>
  );
}

function DialogPanel({ id, host }: { id: PanelId; host: PanelHostContext }) {
  const { t } = useTranslation();
  return (
    <Suspense fallback={<div className="modal-overlay"><Spinner size="lg" label={t('panels.loadingPanel', { name: t(getPanel(id).titleKey) })} /></div>}>
      <PanelContent id={id} host={host} asDialog />
    </Suspense>
  );
}

/** Every open panel, with the frame its descriptor and the layout give it. */
export default function PanelDock({ host }: { host: PanelHostContext }) {
  const { t } = useTranslation();
  const layout = useAtomValue(shellLayoutAtom);
  const widths = useAtomValue(panelWidthsAtom);
  const floats = useAtomValue(floatingPanelsAtom);
  const consoleOpen = useAtomValue(consoleOpenAtom);
  const focusMode = useAtomValue(focusModeAtom);
  const [drag, setDrag] = useState<{ id: PanelId; zone: DockZone } | null>(null);

  // A floating panel follows the pointer; dropped on a window edge it docks
  // to that side.
  const startDrag = useCallback((id: PanelId, startX: number, startY: number, origin: FloatingPosition) => {
    setDrag({ id, zone: null });
    document.body.classList.add('is-dragging-panel');
    const onMove = (event: MouseEvent) => {
      setFloatingPanel(id, { x: origin.x + event.clientX - startX, y: origin.y + event.clientY - startY });
      const zone = dockZone(event.clientX);
      setDrag(current => (current?.zone === zone ? current : { id, zone }));
    };
    const onUp = (event: MouseEvent) => {
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
      setDrag(null);
      document.body.classList.remove('is-dragging-panel');
      const zone = dockZone(event.clientX);
      if (zone) {
        setFloatingPanel(id, null);
        setPanelSide(id, zone);
      }
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  }, []);

  const { bounds, reservedDrawerWidth, console: consoleLayout } = layout;
  const storedWidth = (id: PanelId) => widths[id] ?? DEFAULT_PANEL_WIDTH;
  const frame = (id: PanelId, placement: 'left' | 'right' | 'float', offset: number, width: number) => {
    const floating = placement === 'float' ? floats[id] : undefined;
    const style: CSSProperties = floating
      ? {
        left: Math.max(0, Math.min(floating.x, bounds.width - reservedDrawerWidth - width)),
        top: Math.max(0, Math.min(floating.y, bounds.height - 180)),
        width,
      }
      : placement === 'right' ? { right: offset, width } : { left: offset, width };
    return (
      <DockFrame
        key={id}
        id={id}
        host={host}
        style={style}
        width={width}
        storedWidth={storedWidth(id)}
        isRight={placement === 'right'}
        floating={floating}
        suspended={consoleHidesRailPanel(consoleLayout.exclusive, consoleOpen, focusMode, placement === 'float')}
        dragging={drag?.id === id}
        onDragStart={startDrag}
      />
    );
  };
  const floatingWidth = (id: PanelId) => Math.min(storedWidth(id), Math.max(0, bounds.width - reservedDrawerWidth));

  return (
    <>
      {drag && (
        <>
          <div className={`panel-dropzone panel-dropzone-left ${drag.zone === 'left' ? 'is-active' : ''}`}>
            <Icon name="dockPanel" size={18} />
            <span>{t('panels.dockLeftDropzone')}</span>
          </div>
          <div className={`panel-dropzone panel-dropzone-right ${drag.zone === 'right' ? 'is-active' : ''}`}>
            <Icon name="dockPanel" size={18} />
            <span>{t('panels.dockRightDropzone')}</span>
          </div>
        </>
      )}
      {[
        ...layout.docked.map(panel => frame(panel.id, panel.side, panel.offset, panel.width)),
        ...layout.floating.map(id => frame(id, 'float', 0, floatingWidth(id))),
      ]}
      {layout.dialogs.map(id => <DialogPanel key={id} id={id} host={host} />)}
    </>
  );
}
