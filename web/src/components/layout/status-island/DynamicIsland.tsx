// The status island: a pill resting at the bottom-centre of the canvas, and
// the editor's notification surface.
//
// Three states (useIslandMode):
//   min  — the pill. Node count (+ host load when the setting asks for it),
//          the AI spinner, and a notification count that opens the
//          notification list. Default.
//   peek — a partial, event-driven expansion. Appears when something new
//          happens (an AI build stage advances, a toast arrives or changes
//          its kind), shows the newest content, and folds back to the pill
//          after a few seconds of quiet. A toast that stays until dismissed
//          (a failed run, a run in progress) keeps the peek open, with its
//          actions. Never opens on its own beyond this — the user stays in
//          control of the full panel.
//   full — the whole panel, only on click: AI build telemetry
//          (DoiTelemetryPanel), the notification feed (NotificationFeed),
//          the workflow's shape (WorkflowStats) and the host's load
//          (SystemStats). Opened from the count, it lists the notifications
//          only.
//
// The morph between states is CSS-driven (`.island-*` classes in index.css):
// one absolutely-positioned container, bottom-centre, animating width,
// max-height and opacity with a snappy spring-ish curve.

import '../../../styles/ux/run-button.css';
import { useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import type { Workflow } from '../../../types';
import { useNotifications } from '../../../state/notifications';
import { DoiPeek, DoiTelemetryPanel, hasDoiActivity, type DoiTelemetry } from './DoiTelemetryPanel';
import { NotificationFeed, NotificationPeek } from './NotificationFeed';
import { SystemStats, useSystemStats } from './SystemStats';
import { useIslandMode } from './useIslandMode';
import { useWorkflowSummary, WorkflowStats } from './WorkflowStats';

interface DynamicIslandProps {
  /** Move only rendered markup; keep the island's state owner stable in App. */
  portalTarget?: HTMLElement | null;
  workflow: Workflow;
  /** Hidden when focus mode is on; the workflow tabs row already shows the name. */
  hidden?: boolean;
  /**
   * Whether the host can report its load at `/system_stats`. Off in the cloud
   * editor, where the only machine behind the endpoint is the stateless Lambda
   * — its CPU/RAM numbers are meaningless and the poll is pure noise. Where it
   * is on, the poll still waits for the "Show CPU and memory use" setting.
   */
  systemStats?: boolean;
  /** AI build telemetry; activity drives the peek state automatically. */
  doi?: DoiTelemetry;
}

export default function DynamicIsland({ workflow, hidden, systemStats = true, doi, portalTarget }: DynamicIslandProps) {
  const { t } = useTranslation();
  const stats = useWorkflowSummary(workflow);
  const notifications = useNotifications();
  const showDoi = hasDoiActivity(doi);
  const { mode, expand, collapse } = useIslandMode(notifications, doi, showDoi);
  const { stats: system, errored: systemErrored } = useSystemStats(systemStats);
  // What the full panel shows: everything, or only the notifications the
  // pill's count stands for.
  const [view, setView] = useState<'all' | 'notifications'>('all');
  const open = (next: 'all' | 'notifications') => {
    setView(next);
    expand();
  };

  if (hidden) return null;

  const sys = system?.system;

  // Don't render an empty pill — wait until there is anything to show.
  if (stats.nodes === 0 && !sys && !showDoi && notifications.length === 0) return null;

  const latestNotification = notifications[0] ?? null;
  const renderIsland = (content: ReactNode) => portalTarget ? createPortal(content, portalTarget) : content;

  // --- min / peek share the pill chrome; full is the panel ------------------
  if (mode !== 'full') {
    const sysSummary = sys
      ? ` · ${sys.cpu_percent.toFixed(0)}% ${t('workflowStats.cpuLabel')} · ${sys.ram_percent.toFixed(0)}% ${t('workflowStats.ramLabel')}`
      : '';
    return renderIsland(
      <div className={`island island-${mode}`} role="status" aria-live="polite">
        <div className="island-pill-row">
          <button
            type="button"
            className="island-pill"
            onClick={() => open('all')}
            title={t('island.expandTitle')}
            aria-expanded={false}
          >
            {doi?.active && <span className="island-spinner" aria-hidden />}
            <span className="island-stats">
              {t('workflowStats.nodeCount', { count: stats.nodes })}{sysSummary}
            </span>
          </button>
          {notifications.length > 0 && (
            <button
              type="button"
              className="island-badge"
              onClick={() => open('notifications')}
              aria-label={t('island.showNotifications', { count: notifications.length })}
              title={t('island.showNotifications', { count: notifications.length })}
            >
              {notifications.length > 9 ? '9+' : notifications.length}
            </button>
          )}
        </div>
        {mode === 'peek' && (showDoi || latestNotification) && (
          <div className="island-peek" data-tone={showDoi ? undefined : latestNotification?.tone}>
            {showDoi
              ? <button type="button" className="island-peek-open" onClick={() => open('all')}><DoiPeek doi={doi} /></button>
              : latestNotification && <NotificationPeek notification={latestNotification} onOpen={() => open('notifications')} />}
          </div>
        )}
      </div>,
    );
  }

  return renderIsland(
    <div className={`island island-full${systemErrored && !sys ? ' is-stale' : ''}`} role="status" aria-live="polite">
      <button
        type="button"
        className="workflow-stats-collapse"
        onClick={collapse}
        aria-label={t('workflowStats.collapseAria')}
        title={t('workflowStats.collapseTitle')}
      >
        −
      </button>
      {view === 'notifications' && notifications.length > 0 ? (
        <NotificationFeed notifications={notifications} />
      ) : (
        <>
          {showDoi && <DoiTelemetryPanel doi={doi} />}
          <NotificationFeed notifications={notifications} />
          <WorkflowStats stats={stats} />
          {/* Only when the backend answers with the host's load. */}
          {system?.system && (
            <SystemStats stats={system} separated={stats.nodes > 0 || showDoi || notifications.length > 0} />
          )}
        </>
      )}
    </div>,
  );
}
