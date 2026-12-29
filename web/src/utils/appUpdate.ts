/**
 * Offer a new desktop version once the editor has loaded.
 *
 * Installing is the user's decision, not ours: a workflow may be mid-run, and
 * restarting under someone would lose it. So this offers, once per launch, and
 * never blocks. The shell asks once more in a native dialog before it
 * downloads, and restarts the app when the update is installed.
 */
import type { TFunction } from 'i18next';
import { notify } from '../state/notifications';
import { checkForUpdate, onUpdateProgress, requestUpdateInstall, type UpdateCheck } from '../desktop/host';
import '../i18n/locales/en-surfaces/update';

const OFFER_ID = 'app-update-available';

function offer(t: TFunction, version: string): void {
  notify({
    id: OFFER_ID,
    title: t('update.availableTitle', { version }),
    message: t('update.availableMessage'),
    tone: 'info',
    // Stays until dismissed: a five-second toast about a restart is a toast
    // nobody reads in time.
    duration: 0,
    actions: [{ label: t('update.installNow'), onClick: () => void install(t, version) }],
  });
}

async function install(t: TFunction, version: string): Promise<void> {
  const stopProgress = onUpdateProgress(({ downloaded, total }) => {
    notify({
      id: OFFER_ID,
      title: t('update.downloadingTitle', { version }),
      tone: 'loading',
      duration: 0,
      progress: total ? Math.round((downloaded / total) * 100) : null,
      dismissible: false,
      actions: [],
    });
  });
  try {
    // false: the person chose "Not now" in the shell's dialog, and the offer
    // stays. Otherwise the app restarts and this never resolves.
    await requestUpdateInstall();
  } catch (error) {
    notify({
      id: OFFER_ID,
      title: t('update.failedTitle'),
      message: error instanceof Error ? error.message : String(error),
      tone: 'error',
      duration: 0,
      dismissible: true,
      actions: [{ label: t('update.installNow'), onClick: () => void install(t, version) }],
    });
  } finally {
    stopProgress();
  }
}

/**
 * Show the offer, if there is one. Returns the shell's answer, or null when
 * the shell could not be asked, so a caller can test the decision without a
 * toast.
 */
export async function offerUpdateOnStartup(t: TFunction): Promise<UpdateCheck | null> {
  let status: UpdateCheck;
  try {
    status = await checkForUpdate();
  } catch {
    // Outside the shell, or refused on this address: there is nothing to offer.
    return null;
  }
  if (status.available && status.version) offer(t, status.version);
  return status;
}
