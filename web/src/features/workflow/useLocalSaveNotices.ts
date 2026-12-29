import { useEffect, useRef } from 'react';
import i18n from '../../i18n';
import { getNotificationsSnapshot, toast } from '../../state/notifications';
import type { LocalNoticeBox, LocalNoticeInput } from './localSaveNotices';

// Dropped when the import fails, so a later conflict asks again. A browser that
// keeps a rejected import answers with the same failure.
let notices: Promise<typeof import('./localSaveNotices')> | undefined;

/**
 * Says in words when another window of the editor overtook a local tab
 * (localSaveNotices.ts, loaded the first time a tab is in that state). The
 * notices read the editor as it is when they arrive, not as it was when they
 * were asked for. Should they not arrive (an update of the app removed their
 * file), a tab whose changes are not stored still gets a lasting warning,
 * which goes with its cause like theirs.
 * `saves` holds no tab in a cloud editor.
 */
export function useLocalSaveNotices({ saves, workflows, activeId, loadLatest, saveAsCopy }: LocalNoticeInput): void {
  const box = useRef<LocalNoticeBox>({}).current;
  // The tabs that got the warning given in place of the notices.
  const fallback = useRef(new Set<string>()).current;
  useEffect(() => {
    box.input = { saves, workflows, activeId, loadLatest, saveAsCopy };
    for (const id of fallback) {
      if (saves.get(id)?.state === 'conflict' && workflows.some(wf => wf.id === id)) continue;
      toast.dismiss(`local-save-${id}`);
      fallback.delete(id);
    }
    const owed = [...saves.values()].some(save => save.state === 'conflict' || save.state === 'stale');
    if (!owed && (!box.started || !notices)) return;
    box.started = true;
    (notices ??= import('./localSaveNotices')).then(unit => unit.syncLocalSaveNotices(box), () => {
      notices = undefined;
      const shown = getNotificationsSnapshot();
      for (const [id, save] of box.input!.saves) {
        if (save.state !== 'conflict') continue;
        fallback.add(id);
        const noticeId = `local-save-${id}`;
        if (!shown.some(item => item.id === noticeId)) {
          toast.warning(i18n.t('workflowTabs.save.localConflict'), { id: noticeId, duration: 0 });
        }
      }
    });
  }, [box, fallback, saves, workflows, activeId, loadLatest, saveAsCopy]);
}
