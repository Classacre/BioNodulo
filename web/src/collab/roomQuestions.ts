// The questions a room's first sync puts to the person, in the rare cases
// where nothing says whether the tab or the room is newer (firstSync.ts).
// Each has an answer that loses nothing; that one is the primary button.

import i18n from '../i18n';
import { choiceDialog, type DialogChoice } from '../state/dialogs';
import type { RoomAnswer, RoomQuestion } from './firstSync';
import '../i18n/locales/en-surfaces/collab';

type Answer = Exclude<RoomAnswer, null>;

/** `moot`: once it is aborted the question no longer stands; it closes and is answered with null. */
export async function askRoomQuestion(question: RoomQuestion, moot?: AbortSignal): Promise<RoomAnswer> {
  const t = i18n.t.bind(i18n);
  const name = question.workflowName || t('common.untitled');
  const mine: DialogChoice<Answer> = { value: 'mine', label: t('collab.firstSync.keepMine') };
  const theirs: DialogChoice<Answer> = { value: 'theirs', label: t('collab.firstSync.useSession') };
  const title = t('collab.firstSync.title');
  if (question.kind === 'saved') {
    // The tab shows the saved version: that one is "mine".
    return choiceDialog<Answer>({
      title,
      message: t('collab.firstSync.savedMessage', { name }),
      choices: [theirs, mine, { value: 'both', label: t('collab.firstSync.keepBoth'), primary: true }],
    });
  }
  if (question.kind === 'overlap') {
    return choiceDialog<Answer>({
      title,
      message: t('collab.firstSync.overlapMessage', { name }),
      choices: [theirs, { ...mine, primary: true }],
    });
  }
  // Taking the session's version keeps the person's own as a copy, and changes nothing for the others.
  return choiceDialog<Answer>({
    title,
    message: t('collab.firstSync.sessionMessage', { name }),
    choices: [mine, { ...theirs, primary: true }],
  }, moot);
}
