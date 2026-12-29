import { useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { getNotificationsSnapshot, toast } from '../../state/notifications';
import type { CloudSaveStates } from './cloudSaveQueue';

type Notice = 'failed' | 'conflict' | 'deleted';

/**
 * One message per tab whose cloud save needs the user: a failed save offers a
 * retry, a tab whose row holds someone else's newer revision offers to load
 * that revision or to save the tab's content as a copy, and a tab whose row
 * was deleted offers to save its content as a copy. The message goes when the
 * tab is saved again or closed.
 *
 * A conflict or a deleted row cannot be left behind by closing its message:
 * the message comes back with the next edit of that tab and when the tab is
 * opened again, since its actions are the only way to get the tab saved.
 */
export function useCloudSaveNotices(states: CloudSaveStates, activeId: string | undefined, actions: {
  retry: (id: string) => void;
  loadLatest: (id: string) => void;
  saveAsCopy: (id: string) => void;
}): void {
  const { t } = useTranslation();
  // Per tab, the message it has and the content it was last shown or seen for.
  const shown = useRef(new Map<string, { notice: Notice; key: string }>());
  const lastActive = useRef(activeId);
  const latest = useRef(actions);
  latest.current = actions;
  useEffect(() => {
    const opened = activeId !== lastActive.current ? activeId : undefined;
    lastActive.current = activeId;
    const wanted = new Map<string, { notice: Notice; key: string }>();
    for (const [id, state] of Object.entries(states)) {
      if (state.phase !== 'error') continue;
      wanted.set(id, { notice: state.gone ? 'deleted' : state.conflict ? 'conflict' : 'failed', key: state.key });
    }
    for (const id of [...shown.current.keys()]) {
      if (wanted.has(id)) continue;
      toast.dismiss(`cloud-save-${id}`);
      shown.current.delete(id);
    }
    const visible = new Set(getNotificationsSnapshot().map(notification => notification.id));
    for (const [id, want] of wanted) {
      const last = shown.current.get(id);
      const toastId = `cloud-save-${id}`;
      if (want.notice !== 'failed') {
        if (last?.notice === want.notice) {
          if (visible.has(toastId)) {
            shown.current.set(id, want);
            continue;
          }
          // Closed by the user: owed again for an edit made since, or when the tab comes back on screen.
          if (last.key === want.key && opened !== id) continue;
        }
        shown.current.set(id, want);
        const saveAsCopy = { label: t('cloudSave.saveAsCopy'), onClick: () => latest.current.saveAsCopy(id) };
        toast.show(want.notice === 'deleted' ? {
          id: toastId, tone: 'warning', duration: 0, dismissible: true,
          title: t('cloudSave.deletedTitle'),
          message: t('cloudSave.deletedMessage'),
          actions: [saveAsCopy],
        } : {
          id: toastId, tone: 'warning', duration: 0, dismissible: true,
          title: t('cloudSave.conflictTitle'),
          message: t('cloudSave.conflictMessage'),
          actions: [{ label: t('cloudSave.loadLatest'), onClick: () => latest.current.loadLatest(id) }, saveAsCopy],
        });
      } else {
        if (last?.notice === 'failed') continue;
        shown.current.set(id, want);
        toast.show({
          id: toastId, tone: 'error', duration: 0, dismissible: true,
          title: t('cloudSave.failedTitle'),
          message: t('cloudSave.failedMessage'),
          actions: [{ label: t('cloudSave.retry'), onClick: () => latest.current.retry(id), dismiss: true }],
        });
      }
    }
  }, [states, activeId, t]);
}
