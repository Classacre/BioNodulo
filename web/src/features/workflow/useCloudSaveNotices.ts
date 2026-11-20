import { useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { toast } from '../../state/notifications';
import type { CloudSaveStates } from './cloudSaveQueue';

type Notice = 'failed' | 'conflict';

/**
 * One message per tab whose cloud save needs the user: a failed save offers a
 * retry, and a save held back because someone else saved a newer revision
 * offers to load that revision. The message goes when the tab is saved again
 * or closed.
 */
export function useCloudSaveNotices(states: CloudSaveStates, actions: {
  retry: (id: string) => void;
  loadLatest: (id: string) => void;
}): void {
  const { t } = useTranslation();
  const shown = useRef(new Map<string, Notice>());
  const latest = useRef(actions);
  latest.current = actions;
  useEffect(() => {
    const wanted = new Map<string, Notice>();
    for (const [id, state] of Object.entries(states)) {
      if (state.phase === 'error') wanted.set(id, state.conflict ? 'conflict' : 'failed');
    }
    for (const id of [...shown.current.keys()]) {
      if (wanted.has(id)) continue;
      toast.dismiss(`cloud-save-${id}`);
      shown.current.delete(id);
    }
    for (const [id, notice] of wanted) {
      if (shown.current.get(id) === notice) continue;
      shown.current.set(id, notice);
      if (notice === 'conflict') {
        toast.show({
          id: `cloud-save-${id}`, tone: 'warning', duration: 0, dismissible: true,
          title: t('cloudSave.conflictTitle'),
          message: t('cloudSave.conflictMessage'),
          actions: [{ label: t('cloudSave.loadLatest'), onClick: () => latest.current.loadLatest(id) }],
        });
      } else {
        toast.show({
          id: `cloud-save-${id}`, tone: 'error', duration: 0, dismissible: true,
          title: t('cloudSave.failedTitle'),
          message: t('cloudSave.failedMessage'),
          actions: [{ label: t('cloudSave.retry'), onClick: () => latest.current.retry(id), dismiss: true }],
        });
      }
    }
  }, [states, t]);
}
