import '../../styles/ux/run-button.css';
import { useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react';
import { useAtomValue } from 'jotai';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import Icon from '../ui/Icon';
import { Menu, type MenuItem } from '../ui/Menu';
import { useCommandContext } from '../../commands/context';
import { useCommand } from '../../commands/useCommand';
import { environmentInstallAtom } from '../../hooks/workflow/useDependencyInstall';
import {
  activeRunProgressAtom, otherActiveRunsAtom, progressPercent, type OtherActiveRuns, type RunProgress,
} from '../../features/runs/runProgress';
import { runQuestionOpenAtom, runSubmittingAtom, runUploadingAtom } from '../../state/runAtoms';

function withShortcut(label: string, binding?: string | null): string {
  return binding ? `${label} (${binding})` : label;
}

/** "Running 3 of 12 · FastQC +1 · 2 queued. Click to stop." "+1" is one more step running beside the named one; Stop also stops the other runs it names. */
function stopTooltip(progress: RunProgress, others: OtherActiveRuns, t: TFunction): string {
  const parts: string[] = [];
  if (progress.status === 'pending') parts.push(t('topbar.runWaiting'));
  else if (progress.total > 0) {
    parts.push(t('topbar.runStep', { index: Math.min(progress.completed + 1, progress.total), total: progress.total }));
  } else parts.push(t('topbar.runRunning'));
  if (progress.currentNodeTitle) {
    parts.push(progress.otherRunningSteps > 0 ? `${progress.currentNodeTitle} +${progress.otherRunningSteps}` : progress.currentNodeTitle);
  }
  if (others.running > 0) parts.push(t('topbar.runAlsoRunning', { count: others.running }));
  if (others.queued > 0) parts.push(t('topbar.runQueued', { count: others.queued }));
  return t('topbar.clickToStop', { status: parts.join(' · ') });
}

export type RunButtonState = 'idle' | 'submitting' | 'running';

export interface RunButtonProps {
  /** The run menu under the chevron (and the mode chip). */
  menuItems: MenuItem[];
  /** Tooltip of the chevron. */
  menuTitle: string;
  /** Names of the modes that change what Run does, such as a dry run or a queue mode. */
  modes?: readonly string[];
  /** What the person should know about those modes now (a queue mode that is paused, and why). */
  modesNote?: string | null;
  /** How many problems would stop a run; shown as a count on the button's corner when above 0. */
  blockedCount?: number;
  /** How many runs a press starts; above 1 the button says so. */
  runCount?: number;
}

/**
 * The split Run button. It answers one question for the whole run: idle it
 * runs the workflow; while the request is out it waits; while the open
 * workflow has a pending or running run this person started it is Stop, with
 * the run's progress along its bottom edge. Someone else's run of the same
 * workflow leaves it on Run.
 */
export default function RunButton({ menuItems, menuTitle, modes = [], modesNote = null, blockedCount = 0, runCount = 1 }: RunButtonProps) {
  const { t } = useTranslation();
  const submitting = useAtomValue(runSubmittingAtom);
  // A question of the press is open: nothing is being sent, so no spinner.
  const answering = useAtomValue(runQuestionOpenAtom);
  const progress = useAtomValue(activeRunProgressAtom);
  const others = useAtomValue(otherActiveRunsAtom);
  // Read so the button follows what a press of Run waits for: an install, or the upload of its files.
  const install = useAtomValue(environmentInstallAtom);
  const uploading = useAtomValue(runUploadingAtom);
  const readOnly = Boolean(useCommandContext()?.readOnlyViewer);
  const runCommand = useCommand('workflow.run');
  const stopCommand = useCommand('run.stop');
  const [menu, setMenu] = useState<{ focus: 'first' | 'last' } | null>(null);
  const toggleRef = useRef<HTMLButtonElement | null>(null);
  // A press on the chip closes an open menu before the chip's click lands; the
  // click must then leave it closed instead of opening it again.
  const menuOpenAtPress = useRef(false);

  const state: RunButtonState = progress ? 'running' : submitting ? 'submitting' : 'idle';
  const blocked = state === 'idle' && blockedCount > 0;
  // A press that waits for its workflow's tools or files has no run yet, and
  // can still be stopped: the button offers Stop for it.
  const waiting = !progress && submitting && !answering && (install !== null || uploading !== null) && stopCommand.enabled;
  const stoppable = Boolean(progress) || waiting;

  const runLabel = runCount > 1 ? t('topbar.runTimes', { count: runCount }) : t('topbar.run');
  let tooltip: string;
  if (progress) tooltip = withShortcut(stopTooltip(progress, others, t), stopCommand.shortcut);
  else if (waiting) {
    const status = t(uploading !== null ? 'topbar.runUploading' : 'topbar.runWaitingForTools');
    tooltip = withShortcut(t('topbar.clickToStop', { status }), stopCommand.shortcut);
  }
  else if (submitting) tooltip = t('topbar.runSubmitting');
  else {
    const press = runCount > 1 ? t('topbar.runWorkflowTimes', { count: runCount }) : t('topbar.runWorkflow');
    const label = blocked ? `${press}. ${t('topbar.runBlocked', { count: blockedCount })}` : press;
    tooltip = withShortcut(label, runCommand.shortcut);
  }

  const onToggleKeyDown = (event: ReactKeyboardEvent<HTMLButtonElement>) => {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      setMenu({ focus: event.key === 'ArrowDown' ? 'first' : 'last' });
    }
  };
  const percent = progress ? progressPercent(progress) : 0;

  return (
    <div className={`run-split-button${stoppable ? ' is-running' : ''}`} data-state={state}>
      <button
        type="button"
        className={`btn btn-sm run-split-main${stoppable ? ' is-stop' : ' btn-primary'}`}
        onClick={() => { void (stoppable ? stopCommand.run() : runCommand.run()); }}
        disabled={stoppable ? readOnly : !runCommand.enabled}
        title={tooltip}
        aria-label={tooltip}
      >
        {stoppable
          ? <Icon name="stop" size={14} />
          : submitting && !answering ? <Icon name="spinner" size={14} /> : <Icon name="play" size={14} />}
        <span className="run-split-label" data-sizer={stoppable ? runLabel : t('topbar.stop')}>
          {stoppable ? t('topbar.stop') : runLabel}
        </span>
        {blocked && (
          <span className="run-blocked-mark" aria-hidden>{blockedCount}</span>
        )}
        {progress && (
          <span className={`run-progress${progress.total > 0 ? '' : ' is-indeterminate'}`} aria-hidden>
            <span style={progress.total > 0 ? { width: `${percent}%` } : undefined} />
          </span>
        )}
      </button>
      {modes.length > 0 && (
        <button
          type="button"
          className="btn btn-sm run-mode-chip"
          onMouseDown={() => { menuOpenAtPress.current = menu !== null; }}
          onClick={() => {
            if (menuOpenAtPress.current) {
              menuOpenAtPress.current = false;
              return;
            }
            setMenu({ focus: 'first' });
          }}
          aria-haspopup="menu"
          title={modesNote ?? t('topbar.modeChipTitle', { mode: modes.join(' · ') })}
        >
          <span className="run-mode-chip-label">{modes.join(' · ')}</span>
        </button>
      )}
      {/* Always rendered: without it the Run half keeps its flat inner edge
          and reads as a button that has been cut off. Its menu stays
          available while Run cannot be pressed, and then it is drawn as a
          plain button, not as the accent half of a Run that is enabled. */}
      <button
        ref={toggleRef}
        type="button"
        className={`btn btn-sm run-split-toggle${stoppable || !runCommand.enabled ? '' : ' btn-primary'}${menu ? ' is-open' : ''}`}
        onClick={() => setMenu(open => (open ? null : { focus: 'first' }))}
        onKeyDown={onToggleKeyDown}
        aria-haspopup="menu"
        aria-expanded={menu !== null}
        aria-label={t('topbar.runOptions')}
        title={menuTitle}
      >
        <Icon name="chevronDown" size={12} />
      </button>
      {menu && (
        <Menu
          items={menuItems}
          anchorRef={toggleRef}
          align="end"
          initialFocus={menu.focus}
          label={t('topbar.runOptions')}
          onClose={() => setMenu(null)}
        />
      )}
    </div>
  );
}
