// What the desktop app says about its cloud account when something is wrong
// with it: the message that a sign-in has ended, and why the website gave no
// answer. Loaded on first use.
import i18n from '../../i18n';
import { WebsiteApiError } from '../../api/website';
import { SIGNED_OUT_NOTICE_ID } from '../../hooks/cloud/desktopOAuth';
import { toast } from '../../state/notifications';
import { openPanel } from '../layout/layoutActions';
import '../../i18n/locales/en-surfaces/accountNotices';

/** The sign-in provider ended the sign-in. Stays until it is closed or somebody signs in. */
export function signedOutNotice(): void {
  toast.warning(i18n.t('accountNotices.signedOutTitle'), {
    id: SIGNED_OUT_NOTICE_ID, message: i18n.t('accountNotices.signedOutText'), duration: 0,
    actions: [{ label: i18n.t('accountNotices.openAccount'), dismiss: true, onClick: () => openPanel('user') }],
  });
}

/** Why the website told nothing about the account: no usable answer, the sign-in refused, or no team to answer for. */
export type CloudTrouble = 'noAnswer' | 'refused' | 'noTeam';

export function cloudTrouble(error: unknown): CloudTrouble {
  const status = error instanceof WebsiteApiError ? error.status : 0;
  // A 403 without a named team is about the token's rights, not about a team.
  if (status === 401 || status === 403) return 'refused';
  return status === 404 ? 'noTeam' : 'noAnswer';
}
