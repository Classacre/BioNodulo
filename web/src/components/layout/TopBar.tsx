import '../../styles/ux/run-button.css';
import { memo, useEffect, useRef, useState } from 'react';
import { useAtom, useAtomValue, useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import Icon from '../ui/Icon';
import type { MenuItem } from '../ui/Menu';
import AppMenu from './AppMenu';
import RunButton from './RunButton';
import CollabBadge from '../../collab/CollabBadge';
import { CommandButton } from '../../commands/CommandButton';
import { useCommandContext } from '../../commands/context';
import { useCommand } from '../../commands/useCommand';
import { blockerCountAtom } from '../../features/issues/issuesStore';
import { useQueuePause, type QueuePause } from '../../features/runs/foreignContent';
import { openPanel } from '../../features/layout/layoutActions';
import { getMcpRuntime } from '../../mcp/runtime';
import { queueModeAtom } from '../../hooks/workflow/useQueueMode';
import { cloudAccountAtom, cloudConfigAtom } from '../../state/appAtoms';
import { aiDrawerOpenAtom, runsDrawerOpenAtom } from '../../features/layout/dockLayout';
import { assistantMarkAtom, rightDockWaiting, shellLayoutAtom } from '../../features/layout/shellLayout';
import { openWorkflowIdAtom, openWorkflowNamesAtom } from '../../state/openTab';
import { batchCountAtom, dryRunPreviewAtom, resumeCheckpointAtom } from '../../state/runAtoms';
import { connectionStatusAtom, queuedRunCountAtom, type ConnectionStatus } from '../../state/runs';
import type { QueueMode } from '../../types';

function withShortcut(label: string, binding?: string | null): string {
  return binding ? `${label} (${binding})` : label;
}

export interface TopBarProps {
  /** Asks the MCP host for full screen; without it there is no button. */
  onHostFullscreen?: () => void;
}

/**
 * The signed-in cloud user and their credits, linking to billing. Shown inside
 * an MCP host, which acts for the account and team it connected; the hosted
 * editor and the desktop app name the account in the Account panel instead.
 */
function useCloudAccount() {
  const config = useAtomValue(cloudConfigAtom);
  const account = useAtomValue(cloudAccountAtom);
  if (!getMcpRuntime() || !config?.user?.id) return null;
  return {
    userName: config.user.name ?? '',
    userEmail: config.user.email ?? '',
    creditsRemaining: account?.credits.remaining ?? null,
    accountUrl: config.accountUrl,
  };
}

const QUEUE_MODE_KEYS: Record<QueueMode, string> = {
  manual: 'topbar.queueModeManual',
  change: 'topbar.queueModeChange',
  instant: 'topbar.queueModeInstant',
};

const QUEUE_PAUSE_KEYS: Record<QueuePause, string> = {
  room: 'topbar.queuePausedRoom',
  foreign: 'topbar.queuePausedForeign',
};

/** How long the run event socket may be down before the top bar says so. */
export const CONNECTION_NOTICE_DELAY_MS = 2000;

/**
 * Whether the top bar should say that run events are not arriving: the
 * socket has been reconnecting, or has given up, for longer than a moment.
 * Before the socket was ever started (the hosted editor never has one) it
 * says nothing, and "reconnecting" is said only of a socket that was
 * connected before: its first attempt reports the same state, and a backend
 * that is slow to accept it at start-up has lost nothing yet.
 */
function useConnectionNotice(): Exclude<ConnectionStatus, 'open'> | null {
  const status = useAtomValue(connectionStatusAtom);
  const started = useRef(false);
  const connected = useRef(false);
  const [settled, setSettled] = useState<ConnectionStatus | null>(null);
  useEffect(() => {
    if (status !== 'closed') started.current = true;
    if (status === 'open') connected.current = true;
    const quiet = status === 'open'
      || (status === 'closed' && !started.current)
      || (status === 'reconnecting' && !connected.current);
    const timer = window.setTimeout(() => {
      setSettled(quiet ? null : status);
    }, status === 'open' ? 0 : CONNECTION_NOTICE_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [status]);
  return settled !== null && settled === status && settled !== 'open' ? settled : null;
}

function ConnectionChip() {
  const { t } = useTranslation();
  const notice = useConnectionNotice();
  if (!notice) return null;
  const closed = notice === 'closed';
  return (
    <span
      className="connection-chip"
      data-status={notice}
      role="status"
      title={t(closed ? 'topbar.connectionClosedTitle' : 'topbar.connectionReconnectingTitle')}
    >
      {t(closed ? 'topbar.connectionClosed' : 'topbar.connectionReconnecting')}
    </span>
  );
}

/** Opens and closes the Runs panel; the badge counts the pending and running runs. */
function RunsButton() {
  const { t } = useTranslation();
  const activeRuns = useAtomValue(queuedRunCountAtom);
  const open = useAtomValue(runsDrawerOpenAtom);
  // Open for want of nothing but room: not pressed, and pressing it brings it back.
  const layout = useAtomValue(shellLayoutAtom);
  const waiting = open && rightDockWaiting(layout, 'runs');
  const label = activeRuns > 0 ? t('topbar.runsActive', { count: activeRuns }) : t('topbar.runs');
  return (
    <CommandButton
      commandId="runs.toggle"
      className={`btn btn-sm runs-button${waiting ? ' is-waiting' : ''}`}
      label={waiting ? `${t('topbar.showRuns')}. ${t('panels.waitingHint')}` : t('topbar.showRuns')}
      aria-label={waiting ? `${label}. ${t('panels.waitingHint')}` : label}
      aria-pressed={open && !waiting}
    >
      {t('topbar.runs')}
      {/* On the button's corner, out of its layout, its number drawn by CSS: no count moves the controls beside this button. */}
      <span
        className="runs-button-badge"
        data-count={activeRuns > 99 ? '99+' : activeRuns}
        data-idle={activeRuns === 0 ? '' : undefined}
        aria-hidden
      />
    </CommandButton>
  );
}

const AI_BUTTON_LABEL_KEYS = {
  replying: 'topbar.aiAssistantReplying',
  replied: 'topbar.aiAssistantReplied',
} as const;

/**
 * Shows and hides the assistant. While the assistant is out of sight, a mark
 * on the button says that its reply is on its way or has arrived.
 */
function AIButton() {
  const { t } = useTranslation();
  const command = useCommand('ai.open');
  const hostGuest = Boolean(useCommandContext()?.hostGuest);
  const open = useAtomValue(aiDrawerOpenAtom);
  const layout = useAtomValue(shellLayoutAtom);
  const waiting = open && rightDockWaiting(layout, 'ai');
  const mark = useAtomValue(assistantMarkAtom);
  const name = withShortcut(t(mark ? AI_BUTTON_LABEL_KEYS[mark] : 'topbar.aiAssistant'), command.shortcut);
  const label = waiting ? `${name}. ${t('panels.waitingHint')}` : name;
  // A guest of someone else's host has no assistant: it runs on the host's machine.
  if (hostGuest) return null;
  return (
    <button
      className={`btn btn-ai btn-sm${waiting ? ' is-waiting' : ''}`}
      onClick={() => { void command.run(); }}
      title={label}
      aria-label={label}
      aria-pressed={open && !waiting}
    >
      <Icon name="wand" size={14} />
      {mark && <span className="btn-ai-mark" data-mark={mark} aria-hidden="true" />}
    </button>
  );
}

/**
 * The bar above the canvas. It reads what it shows from the atoms of the run,
 * the queue mode and the open tab, and takes only the MCP host's full-screen
 * request from the shell, so an edit of the open workflow does not draw it.
 */
function TopBar({ onHostFullscreen }: TopBarProps) {
  // The cloud editor has no local queue: dry-run previews, resume checkpoints
  // and the queue mode are host-only and leave the run menu. A guest of
  // someone else's host runs nothing of theirs by a mode either.
  const editorMode = Boolean(useAtomValue(cloudConfigAtom)?.editorMode);
  const hostGuest = Boolean(useCommandContext()?.hostGuest);
  const cloudAccount = useCloudAccount();
  const [batchCount, setBatchCount] = useAtom(batchCountAtom);
  const [chosenQueueMode, setQueueMode] = useAtom(queueModeAtom);
  const queueMode: QueueMode = editorMode || hostGuest ? 'manual' : chosenQueueMode;
  const [dryRunPreview, setDryRunPreview] = useAtom(dryRunPreviewAtom);
  const resumeCheckpointLabel = useAtomValue(resumeCheckpointAtom)?.label ?? null;
  const clearResumeCheckpoint = useSetAtom(resumeCheckpointAtom);
  const workflowId = useAtomValue(openWorkflowIdAtom);
  const workflowNames = useAtomValue(openWorkflowNamesAtom);
  // Why the queue mode does not run the open tab by itself now, if it does not.
  const queuePause = useQueuePause(workflowId);
  const { t } = useTranslation();
  // The menu's run actions follow the Run command's rule: not while a run is
  // being submitted, never for a view-only guest.
  const canRun = useCommand('workflow.run').enabled;
  const exportCommand = useCommand('workflow.export');
  // What would stop a run is listed in Issues; the Run button carries its count.
  const blockedCount = useAtomValue(blockerCountAtom);
  const queueModeLabel = t(QUEUE_MODE_KEYS[queueMode]);
  // A queue mode that is on but leaves the open tab alone says so, and why.
  const pauseNote = !editorMode && queueMode !== 'manual' && queuePause ? t(QUEUE_PAUSE_KEYS[queuePause]) : null;

  const clampedCount = Math.max(1, Math.min(99, batchCount));
  const updateBatchCount = (count: number) => {
    setBatchCount(Math.max(1, Math.min(99, count)));
  };

  // A mode that changes what Run does is named on the button, so it cannot
  // be left on unnoticed.
  const modes = editorMode ? [] : [
    ...(resumeCheckpointLabel ? [t('topbar.modeResume')] : []),
    ...(dryRunPreview ? [t('topbar.modeDryRun')] : []),
    ...(queueMode !== 'manual' ? [pauseNote ? t('topbar.queueModePaused', { mode: queueModeLabel }) : queueModeLabel] : []),
  ];

  const moreItems: MenuItem[] = [
    // Host-only: previews, checkpoints and the queue mode belong to the local
    // execution queue; the cloud run API rejects resume_checkpoint.
    ...(!editorMode ? [
      {
        key: 'dry-run',
        kind: 'checkbox',
        label: t('topbar.dryRunPreview'),
        checked: dryRunPreview,
        keepOpen: true,
        disabled: !canRun,
        onClick: () => setDryRunPreview(!dryRunPreview),
      },
      { key: 'checkpoint-sep', kind: 'separator' },
      {
        key: 'checkpoint',
        kind: 'custom',
        render: () => (
          <div className="run-split-menu-checkpoint">
            <span className="run-split-menu-checkpoint-label">{t('topbar.resumeCheckpoint')}</span>
            <span
              className="run-split-menu-checkpoint-value"
              title={resumeCheckpointLabel ?? t('topbar.noResumeCheckpoint')}
            >
              {resumeCheckpointLabel ?? t('topbar.noResumeCheckpoint')}
            </span>
          </div>
        ),
      },
      {
        key: 'choose-checkpoint',
        icon: 'template',
        label: t('topbar.chooseCheckpoint'),
        disabled: !canRun,
        onClick: () => openPanel('runtimeArtifacts'),
      },
      ...(resumeCheckpointLabel ? [{
        key: 'clear-checkpoint',
        icon: 'close',
        label: t('topbar.clearResumeCheckpoint'),
        disabled: !canRun,
        onClick: () => clearResumeCheckpoint(null),
      }] : []),
      { key: 'queue-sep', kind: 'separator' },
      { key: 'queue-label', kind: 'label', label: t('topbar.queueMode') },
      ...(['manual', 'change', 'instant'] as QueueMode[]).map(mode => ({
        key: `queue-${mode}`,
        kind: 'radio',
        label: t(QUEUE_MODE_KEYS[mode]),
        checked: queueMode === mode,
        onClick: () => setQueueMode(mode),
      }) satisfies MenuItem),
      ...(pauseNote ? [{
        key: 'queue-paused',
        kind: 'custom',
        render: () => <p className="run-split-menu-note" role="note">{pauseNote}</p>,
      } satisfies MenuItem] : []),
      { key: 'sheet-sep', kind: 'separator' },
    ] satisfies MenuItem[] : []),
    { key: 'sheet', commandId: 'workflow.batchSheet', icon: 'template', label: t('topbar.batchFromSheet') },
  ];

  const runMenuItems: MenuItem[] = [
    { key: 'selected', commandId: 'workflow.runSelected', icon: 'play' },
    { key: 'cloud', commandId: 'workflow.runOnCloud', icon: 'server' },
    { key: 'batch-sep', kind: 'separator' },
    { key: 'batch-label', kind: 'label', label: t('topbar.batchCount') },
    {
      key: 'batch',
      kind: 'custom',
      render: () => (
        <div className="run-split-menu-batch">
          <button
            type="button"
            className="run-split-menu-batch-btn"
            aria-label={t('topbar.decreaseBatchCount')}
            title={t('topbar.decreaseBatchCount')}
            disabled={clampedCount <= 1 || !canRun}
            onClick={() => updateBatchCount(clampedCount - 1)}
          >
            <Icon name="minus" size={12} />
          </button>
          <span className="run-split-menu-batch-value" aria-label={t('topbar.batchCount')}>
            {clampedCount}
          </span>
          <button
            type="button"
            className="run-split-menu-batch-btn"
            aria-label={t('topbar.increaseBatchCount')}
            title={t('topbar.increaseBatchCount')}
            disabled={clampedCount >= 99 || !canRun}
            onClick={() => updateBatchCount(clampedCount + 1)}
          >
            <Icon name="plus" size={12} />
          </button>
          <span className="run-split-menu-batch-suffix">
            {t('topbar.batchRuns', { count: clampedCount })}
          </span>
        </div>
      ),
    },
    { key: 'more-sep', kind: 'separator' },
    { key: 'more', icon: 'menu', label: t('topbar.more'), children: moreItems },
  ];

  return (
    <header className="topbar">
      <div className="brand">
        <AppMenu />
        <small>{__APP_VERSION__}</small>
      </div>

      <div className="topbar-spacer" />
      {onHostFullscreen && <button className="btn btn-icon" title={t('topbar.openFullScreen')} aria-label={t('topbar.openFullScreen')} onClick={onHostFullscreen}><Icon name="maximize" size={16} /></button>}

      {cloudAccount && (
        <div className="cloud-account" title={cloudAccount.userEmail || cloudAccount.userName}>
          <span className="cloud-account-user">
            <Icon name="users" size={14} /> {cloudAccount.userName || cloudAccount.userEmail}
          </span>
          {cloudAccount.creditsRemaining != null && (
            cloudAccount.accountUrl ? (
              <a
                className="cloud-account-credits"
                href={`${cloudAccount.accountUrl}/dashboard/billing`}
                target="_blank"
                rel="noopener noreferrer"
                title={t('topbar.cloudCredits', { count: cloudAccount.creditsRemaining })}
              >
                <Icon name="star" size={12} /> {t('topbar.cloudCredits', { count: cloudAccount.creditsRemaining })}
              </a>
            ) : (
              <span className="cloud-account-credits">
                <Icon name="star" size={12} /> {t('topbar.cloudCredits', { count: cloudAccount.creditsRemaining })}
              </span>
            )
          )}
        </div>
      )}

      {/* Sign-in / account access lives only in the left-rail Account panel —
          no top-bar sign-in button. Cloud sign-in is prompted on demand (e.g.
          "Run on Cloud"). */}

      {workflowId !== null && <CollabBadge currentWorkflowId={workflowId} workflowNames={workflowNames} />}

      <div className="run-cluster">
        <ConnectionChip />
        <RunsButton />

        {/* Split button: Run (Stop while a run is going), the mode chip when
            a mode changes what Run does, and the chevron with the run menu. */}
        <RunButton
          menuItems={runMenuItems}
          menuTitle={t('topbar.runOptionsTitle', { count: clampedCount, mode: queueModeLabel })}
          modes={modes}
          modesNote={pauseNote}
          blockedCount={blockedCount}
          // A dry run plans once, whatever the count.
          runCount={!editorMode && dryRunPreview ? 1 : clampedCount}
        />

        {/* Drag-and-drop into the canvas already covers import, so the
            standalone Import button has been removed. Export icon swapped to
            visually match its action (out-of-app). */}
        <button
          className="btn btn-sm"
          onClick={() => { void exportCommand.run(); }}
          title={withShortcut(t('topbar.exportWorkflow'), exportCommand.shortcut)}
          aria-label={withShortcut(t('topbar.exportWorkflow'), exportCommand.shortcut)}
        >
          <Icon name="import" size={14} />
        </button>
        <AIButton />
      </div>
    </header>
  );
}

export default memo(TopBar);
