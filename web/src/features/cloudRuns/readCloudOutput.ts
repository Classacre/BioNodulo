// Reads a result of a cloud run to show it: the window that shows files and
// the pictures on the steps. The website checks the rights and the content; a
// signed address is never asked for. Loaded on first use.
import { atom } from 'jotai';
import { getCloudOutputPreview } from '../../api/website';
import { cloudInviteSessionAtom } from '../../auth/inviteSession';
import { cloudLogStorageKey } from '../../hooks/cloud/useCloudLogStorage';
import i18n from '../../i18n';
import '../../i18n/locales/en-surfaces/cloudPreview';
import { authUserAtom, cloudConfigAtom } from '../../state/appAtoms';
import type { CloudPreviewOutput } from '../../utils/cloudPreview';

/**
 * Whose results may be shown: this person's in this team. Null for a guest on a share link and without a team.
 * In the desktop app only a cloud account has any; its runs are those that were started here.
 */
export const cloudPreviewScopeAtom = atom(get => {
  const config = get(cloudConfigAtom);
  const invite = get(cloudInviteSessionAtom);
  if (config && !config.editorMode) {
    const user = get(authUserAtom);
    return config.accountUrl && user?.kind === 'account' ? cloudLogStorageKey(user.id, 'desktop') : null;
  }
  return !invite || invite.member ? cloudLogStorageKey(config?.user?.id, config?.team?.id) : null;
});

/** The bytes of `output`, or an error that says why they cannot be shown. */
export async function readCloudOutput(runId: string, output: CloudPreviewOutput, signal: AbortSignal, teamId: string): Promise<Blob> {
  const blob = await getCloudOutputPreview(runId, output.key, signal, teamId);
  if (blob.size !== output.size) throw new Error(i18n.t('cloudPreview.sizeMismatch'));
  return blob;
}
