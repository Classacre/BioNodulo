// The status island: a pill resting at the bottom-centre of the canvas, and
// the editor's notification surface.
//
// Three states (useIslandMode):
//   min  — the pill. Node count (+ host load when the setting asks for it),
//          the AI spinner, and beside it the number of notifications, in
//          words, which opens the notification list. Default. On a canvas
//          too low to spare the room (a tall console in a small window) the
//          pill steps aside and only the notifications stay. In the
//          desktop app on a temporary address, a quiet note says so.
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
// The morph between states is CSS-driven (`.island-*` classes in styles/shell.css):
// one absolutely-positioned container, bottom-centre, animating width,
// max-height and opacity with a snappy spring-ish curve.

import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { Workflow } from '../../../types';
import { useNotifications } from '../../../state/notifications';
import { DoiPeek, DoiTelemetryPanel, hasDoiActivity, type DoiTelemetry } from './DoiTelemetryPanel';
import { NotificationFeed, NotificationPeek } from './NotificationFeed';
import { SystemStats, useSystemStats } from './SystemStats';
import { useTemporaryAddress } from './TemporaryAddress';
import { useIslandMode } from './useIslandMode';
import { useWorkflowSummary, WorkflowStats } from './WorkflowStats';

interface DynamicIslandProps {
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

export default function DynamicIsland({ workflow, hidden, systemStats = true, doi }: DynamicIslandProps) {
  const { t } = useTranslation();
  const stats = useWorkflowSummary(workflow);
  const notifications = useNotifications();
  const showDoi = hasDoiActivity(doi);
  const { mode, expand, collapse } = useIslandMode(notifications, doi, showDoi);
  const { stats: system, errored: systemErrored } = useSystemStats(systemStats);
  const away = useTemporaryAddress();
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
  if (stats.nodes === 0 && !sys && !showDoi && notifications.length === 0 && !away) return null;

  const latestNotification = notifications[0] ?? null;
  const awayDetail = away ? t('island.temporaryAddressDetail', { port: away.port, homePort: away.homePort }) : '';

  // --- min / peek share the pill chrome; full is the panel ------------------
  if (mode !== 'full') {
    const sysSummary = sys
      ? ` · ${sys.cpu_percent.toFixed(0)}% ${t('workflowStats.cpuLabel')} · ${sys.ram_percent.toFixed(0)}% ${t('workflowStats.ramLabel')}`
      : '';
    return (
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
              {t('island.notificationCount', { count: notifications.length })}
            </button>
          )}
          {away && <span className="island-note" title={awayDetail}>{t('island.temporaryAddress')}</span>}
        </div>
        {mode === 'peek' && (showDoi || latestNotification) && (
          <div className="island-peek" data-tone={showDoi ? undefined : latestNotification?.tone}>
            {showDoi
              ? <button type="button" className="island-peek-open" onClick={() => open('all')}><DoiPeek doi={doi} /></button>
              : latestNotification && <NotificationPeek notification={latestNotification} onOpen={() => open('notifications')} />}
          </div>
        )}
      </div>
    );
  }

  return (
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
      {away && <p className="island-note-line">{awayDetail}</p>}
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
    </div>
  );
}
