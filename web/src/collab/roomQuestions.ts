// The questions a room's first sync puts to the person, in the rare cases
// where nothing says whether the tab or the room is newer (firstSync.ts).
// Each has an answer that loses nothing; that one is the primary button.

import i18n from '../i18n';
import { choiceDialog } from '../state/dialogs';
import type { RoomAnswer, RoomQuestion } from './firstSync';

type Answer = Exclude<RoomAnswer, null>;

export async function askRoomQuestion(question: RoomQuestion): Promise<RoomAnswer> {
  const t = i18n.t.bind(i18n);
  const name = question.workflowName || t('common.untitled');
  if (question.kind === 'saved') {
    return choiceDialog<Answer>({
      title: t('collab.firstSync.savedTitle'),
      message: t('collab.firstSync.savedMessage', { name }),
      choices: [
        { value: 'theirs', label: t('collab.firstSync.useSession') },
        { value: 'mine', label: t('collab.firstSync.keepSaved') },
        { value: 'both', label: t('collab.firstSync.keepBoth'), primary: true },
      ],
    });
  }
  if (question.kind === 'overlap') {
    return choiceDialog<Answer>({
      title: t('collab.firstSync.overlapTitle'),
      message: t('collab.firstSync.overlapMessage', { name, count: question.count }),
      choices: [
        { value: 'theirs', label: t('collab.firstSync.keepTheirs') },
        { value: 'mine', label: t('collab.firstSync.keepMine'), primary: true },
      ],
    });
  }
  return choiceDialog<Answer>({
    title: t('collab.firstSync.sessionTitle'),
    message: t('collab.firstSync.sessionMessage', { name }),
    choices: [
      { value: 'mine', label: t('collab.firstSync.putMine') },
      { value: 'theirs', label: t('collab.firstSync.takeSession'), primary: true },
    ],
  });
}
