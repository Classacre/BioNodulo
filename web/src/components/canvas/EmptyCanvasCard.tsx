import '../../styles/ux/first-run.css';
import { Fragment, useEffect, useState } from 'react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import { useCommand } from '../../commands/useCommand';
import { zoomModifierName } from '../../commands/gestures';
import { quickAddAtom } from '../../features/canvasInput/quickAdd';
import { useSetting } from '../../settings/store';
import Icon from '../ui/Icon';

/** How long the card takes to fade once the first node exists; matches first-run.css. */
export const EMPTY_CANVAS_FADE_MS = 150;

interface StartRowProps {
  commandId: string;
  icon: string;
  label: string;
  hint?: string;
}

function StartRow({ commandId, icon, label, hint }: StartRowProps) {
  const command = useCommand(commandId);
  if (!command.visible) return null;
  return (
    <button type="button" className="empty-canvas-row" disabled={!command.enabled} onClick={() => { void command.run(); }}>
      <span className="empty-canvas-row-icon" aria-hidden="true"><Icon name={icon} size={16} /></span>
      <span className="empty-canvas-row-text">
        <span className="empty-canvas-row-label">{label}</span>
        {hint && <span className="empty-canvas-row-hint">{hint}</span>}
      </span>
      {command.shortcut && <kbd className="empty-canvas-row-key">{command.shortcut}</kbd>}
    </button>
  );
}

/**
 * What an empty canvas offers instead of a dialog over it: three ways to start
 * and the mouse hints. It sits centred in the part of the canvas no panel
 * covers; only its buttons take pointer events, so a double-click, a drag or
 * a drop anywhere else still reaches the canvas. It fades out when the first
 * node appears and comes back when the last one is deleted.
 */
export default function EmptyCanvasCard({ empty }: { empty: boolean }) {
  const { t } = useTranslation();
  // Quick Add opens over the middle of the canvas: the card steps aside while
  // the search is open and comes back if nothing was added.
  const quickAddOpen = useAtomValue(quickAddAtom) !== null;
  const visible = empty && !quickAddOpen;
  const [panOnScroll] = useSetting('bionodulo.canvas.panOnScroll');
  // Kept mounted for the fade after `visible` turns false.
  const [mounted, setMounted] = useState(visible);
  if (visible && !mounted) setMounted(true);
  useEffect(() => {
    if (visible) return undefined;
    const timer = window.setTimeout(() => setMounted(false), EMPTY_CANVAS_FADE_MS);
    return () => window.clearTimeout(timer);
  }, [visible]);

  if (!visible && !mounted) return null;
  return (
    <div className={`empty-canvas-layer${visible ? '' : ' is-leaving'}`}>
      <section className="empty-canvas-card" aria-label={t('emptyCanvas.regionLabel')} aria-hidden={visible ? undefined : true}>
        <h2 className="empty-canvas-title">{t('emptyCanvas.title')}</h2>
        <div className="empty-canvas-rows">
          <StartRow commandId="rail.templates" icon="template" label={t('emptyCanvas.fromTemplate')} />
          <StartRow commandId="canvas.quickAdd" icon="plus" label={t('emptyCanvas.addNode')} hint={t('emptyCanvas.addNodeHint')} />
          <StartRow commandId="workflow.import" icon="import" label={t('emptyCanvas.openFile')} />
        </div>
        <p className="empty-canvas-hints">
          {/* A line breaks between two hints, never inside one ("Right-|click"). */}
          {t(panOnScroll ? 'emptyCanvas.mouseHints' : 'emptyCanvas.mouseHintsScrollZooms', { mod: zoomModifierName() })
            .split(' · ')
            .map((hint, index) => (
              <Fragment key={hint}>
                {index > 0 && '\u00a0· '}
                <span className="empty-canvas-hint">{hint}</span>
              </Fragment>
            ))}
        </p>
      </section>
    </div>
  );
}
