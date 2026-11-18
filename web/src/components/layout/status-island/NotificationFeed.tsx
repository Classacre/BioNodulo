import { useTranslation } from 'react-i18next';
import { dismissNotification, type NotificationRecord } from '../../../state/notifications';

const TONE_MARK: Record<NotificationRecord['tone'], string> = {
  info: 'ℹ',
  success: '✓',
  warning: '⚠',
  error: '✕',
  loading: '◌',
};

function runAction(notification: NotificationRecord, action: NotificationRecord['actions'][number]) {
  action.onClick(notification.id);
  if (action.dismiss) dismissNotification(notification.id);
}

function ProgressBar({ progress, className }: { progress: number; className: string }) {
  return (
    <span className={className}>
      <span style={{ width: `${Math.min(100, Math.max(0, progress))}%` }} />
    </span>
  );
}

function Actions({ notification }: { notification: NotificationRecord }) {
  if (notification.actions.length === 0) return null;
  return (
    <div className="island-notification-actions">
      {notification.actions.map((action) => (
        <button key={action.label} type="button" onClick={() => runAction(notification, action)}>
          {action.label}
        </button>
      ))}
    </div>
  );
}

/**
 * The newest toast in the peek card: its title and message (three lines at
 * most each), its progress, its actions, and a close button when it stays
 * until dismissed. A click on the text opens the full panel.
 */
export function NotificationPeek({ notification, onOpen }: { notification: NotificationRecord; onOpen: () => void }) {
  const { t } = useTranslation();
  return (
    <>
      <button type="button" className="island-peek-open" onClick={onOpen}>
        <span className="island-peek-title" data-tone={notification.tone}>
          {TONE_MARK[notification.tone]} {notification.title}
        </span>
        {notification.message && (
          <span className="island-peek-line is-message">{notification.message}</span>
        )}
        {notification.progress !== null && (
          <ProgressBar progress={notification.progress} className="island-peek-progress" />
        )}
      </button>
      <Actions notification={notification} />
      {notification.dismissible && notification.expiresAt === null && (
        <button
          type="button"
          className="island-notification-dismiss island-peek-dismiss"
          onClick={() => dismissNotification(notification.id)}
          aria-label={t('island.dismissAria')}
        >
          ×
        </button>
      )}
    </>
  );
}

/** The toasts, newest first, in the full panel: the island is the toast surface. */
export function NotificationFeed({ notifications }: { notifications: NotificationRecord[] }) {
  const { t } = useTranslation();
  if (notifications.length === 0) return null;
  return (
    <div className="island-notifications">
      <div className="island-section-title">{t('island.notificationsTitle')}</div>
      {notifications.slice(0, 6).map((n) => (
        <div key={n.id} className="island-notification" data-tone={n.tone}>
          <span className="island-notification-mark" data-tone={n.tone}>
            {TONE_MARK[n.tone]}
          </span>
          <div className="island-notification-body">
            <div className="island-notification-title">{n.title}</div>
            {n.message && <div className="island-notification-message">{n.message}</div>}
            {n.progress !== null && (
              <div className="island-peek-progress island-notification-progress">
                <span style={{ width: `${Math.min(100, Math.max(0, n.progress))}%` }} />
              </div>
            )}
            <Actions notification={n} />
          </div>
          {n.dismissible && (
            <button
              type="button"
              className="island-notification-dismiss"
              onClick={() => dismissNotification(n.id)}
              aria-label={t('island.dismissAria')}
            >
              ×
            </button>
          )}
        </div>
      ))}
    </div>
  );
}
