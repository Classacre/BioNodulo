// What an undo or a redo says where others work on the workflow too. In a
// shared session: that it could not take the whole step, because someone else
// has changed part of it since, and that part stays as they left it. In a tab
// that follows what is saved elsewhere: that it took back what was not the
// person's own, which the next save then writes.

import i18n from '../../i18n';
import '../../i18n/locales/en-surfaces/auditLog';
import '../../i18n/locales/en-surfaces/collab';
import { toast } from '../../state/notifications';

/** The one notice about what was changed elsewhere (followSaved.ts), which goes with the tab. */
export const CHANGED_ELSEWHERE = 'workflow-changed';

export function sayTookBackOthers(redo: () => void): void {
  toast.info(i18n.t('auditLog.tookBack'), {
    id: CHANGED_ELSEWHERE, actions: [{ label: i18n.t('commandPalette.commands.edit.redo'), onClick: redo, dismiss: true }],
  });
}

export function sayPartKept(): void {
  // One message, however often the person presses the key.
  toast.info(i18n.t('collab.undoKept.title'), { id: 'undo-part-kept', message: i18n.t('collab.undoKept.message') });
}
