import i18n, { setLanguage, type SupportedLanguage } from './index';
import { logError } from '../state/logging';
import { toast } from '../state/notifications';
import { isChunkLoadError } from '../utils/chunkLoad';
import './locales/en-surfaces/settings';

/**
 * Switches the editor's language for a control. A language other than English
 * is loaded on first use, and that can fail (a dropped connection, a page
 * opened before an update). The language then stays as it was, so a control
 * that shows it does too, and the person is told why.
 */
export async function switchLanguage(language: SupportedLanguage): Promise<boolean> {
  try {
    await setLanguage(language);
    return true;
  } catch (error) {
    logError('i18n.switch', error);
    toast.error(i18n.t('settings.languageSwitchFailed'), {
      id: 'language-switch-failed',
      message: isChunkLoadError(error)
        ? i18n.t('errorBoundary.loadFailedHint')
        : error instanceof Error ? error.message : String(error),
    });
    return false;
  }
}
