import { useEffect, useRef } from 'react';
import i18n from '../../i18n';
import { getNotificationsSnapshot, toast } from '../../state/notifications';
import type { LocalNoticeBox, LocalNoticeInput } from './localSaveNotices';

// The browser keeps a rejected import: every later call gets the same failure.
let notices: Promise<typeof import('./localSaveNotices')> | undefined;

/**
 * Says in words when another window of the editor overtook a local tab
 * (localSaveNotices.ts, loaded the first time a tab is in that state). The
 * notices read the editor as it is when they arrive, not as it was when they
 * were asked for. Should they not arrive (an update of the app removed their
 * file), a tab whose changes are not stored still gets a lasting warning.
 * `saves` holds no tab in a cloud editor.
 */
export function useLocalSaveNotices({ saves, workflows, activeId, loadLatest, saveAsCopy }: LocalNoticeInput): void {
  const box = useRef<LocalNoticeBox>({}).current;
  useEffect(() => {
    box.input = { saves, workflows, activeId, loadLatest, saveAsCopy };
    if (!box.started && ![...saves.values()].some(save => save.state === 'conflict' || save.state === 'stale')) return;
    box.started = true;
    (notices ??= import('./localSaveNotices')).then(unit => unit.syncLocalSaveNotices(box), () => {
      const shown = getNotificationsSnapshot();
      for (const [id, save] of box.input!.saves) {
        const noticeId = `local-save-${id}`;
        if (save.state === 'conflict' && !shown.some(item => item.id === noticeId)) {
          toast.warning(i18n.t('workflowTabs.save.localConflict'), { id: noticeId, duration: 0 });
        }
      }
    });
  }, [box, saves, workflows, activeId, loadLatest, saveAsCopy]);
}
