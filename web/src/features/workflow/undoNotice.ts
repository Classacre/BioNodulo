// What an undo or a redo in a shared session says when it could not take the
// whole step: someone else has changed part of it since, and that part stays
// as they left it.

import i18n from '../../i18n';
import '../../i18n/locales/en-surfaces/collab';
import { toast } from '../../state/notifications';

export function sayPartKept(): void {
  // One message, however often the person presses the key.
  toast.info(i18n.t('collab.undoKept.title'), { id: 'undo-part-kept', message: i18n.t('collab.undoKept.message') });
}
