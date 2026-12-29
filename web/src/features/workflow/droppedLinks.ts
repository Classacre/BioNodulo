// The message about links that were left out of a workflow when it opened: they
// could not be read, or lead to a node that is not there. The run refuses such
// a link, and nobody can see it on the canvas. Loaded when there are any
// (noteDroppedLinks in openWorkflow.ts).
import i18n from '../../i18n';
import '../../i18n/locales/en-surfaces/droppedLinks';
import { toast } from '../../state/notifications';

/** One message per workflow; it stays until the person closes it. */
export function tellOfDroppedLinks(id: string, name: string, count: number): void {
  toast.warning(i18n.t('droppedLinks.title', { count, name: name || i18n.t('common.untitled') }), {
    id: `dropped-links:${id}`,
    message: i18n.t('droppedLinks.message', { count }),
    duration: null,
  });
}
