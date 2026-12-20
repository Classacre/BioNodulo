// An action whose code loads on first use fails when that code cannot be
// fetched (utils/chunkLoad.ts). Only a reload helps, so the person is told so,
// with Reload, instead of the action doing nothing. This module is on the
// start-up path on purpose: when code cannot be fetched, more code would not be
// either.
import i18n from '../i18n';
import { toast } from '../state/notifications';
import { isChunkLoadError } from './chunkLoad';

/** Shows the load-failed message with Reload when `error` is a failed code load; says whether it did. */
export function notifyCodeLoadFailure(error: unknown): boolean {
  if (!isChunkLoadError(error)) return false;
  toast.error(i18n.t('errorBoundary.loadFailedTitle'), {
    id: 'code-load-failed',
    message: i18n.t('errorBoundary.loadFailedHint'),
    duration: null,
    actions: [{ label: i18n.t('errorBoundary.reload'), onClick: () => window.location.reload() }],
  });
  return true;
}
