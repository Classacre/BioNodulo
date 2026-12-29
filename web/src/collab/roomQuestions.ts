// The questions a room's first sync puts to the person, in the rare cases
// where nothing says whether the tab or the room is newer (firstSync.ts).
// Each has an answer that loses nothing; that one is the primary button.
//
// A question often follows a link that was just made, which opens the Share
// dialog (in the hosted editor the invite dialog). Dialogs lie on each other
// in the order they are drawn, and that dialog's code may arrive after the
// question, or its link be finished while the question is open: it would then
// cover a question the session waits for. So it is put aside, not covered,
// and comes back after the answer.

import { getDefaultStore } from 'jotai';
import { activeModalAtom, closeModal, openModal } from '../features/modals/modalRegistry';
import i18n from '../i18n';
import { choiceDialog, type DialogChoice } from '../state/dialogs';
import type { RoomAnswer, RoomQuestion } from './firstSync';
import '../i18n/locales/en-surfaces/collab';

type Answer = Exclude<RoomAnswer, null>;

/** Asks with the dialogs that show a link out of the way, and brings the one that was open back afterwards. */
async function withoutLinkDialog<T>(ask: () => Promise<T>): Promise<T> {
  const store = getDefaultStore();
  let aside = null as 'share' | 'invite' | null;
  const putAside = () => {
    const id = store.get(activeModalAtom)?.id;
    if (id !== 'share' && id !== 'invite') return;
    aside ??= id;
    closeModal(id);
  };
  putAside();
  const stopWatching = store.sub(activeModalAtom, putAside);
  try {
    return await ask();
  } finally {
    stopWatching();
    // Another dialog that was opened meanwhile stays.
    if (aside && !store.get(activeModalAtom)) openModal(aside);
  }
}

/** `moot`: once it is aborted the question no longer stands; it closes and is answered with null. */
export function askRoomQuestion(question: RoomQuestion, moot?: AbortSignal): Promise<RoomAnswer> {
  return withoutLinkDialog(() => ask(question, moot));
}

function ask(question: RoomQuestion, moot?: AbortSignal): Promise<RoomAnswer> {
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
    }, moot);
  }
  if (question.kind === 'overlap') {
    return choiceDialog<Answer>({
      title,
      message: t('collab.firstSync.overlapMessage', { name }),
      choices: [theirs, { ...mine, primary: true }],
    }, moot);
  }
  // Taking the session's version keeps the person's own as a copy, and changes nothing for the others.
  return choiceDialog<Answer>({
    title,
    message: t('collab.firstSync.sessionMessage', { name }),
    choices: [mine, { ...theirs, primary: true }],
  }, moot);
}
