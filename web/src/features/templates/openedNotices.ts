// What the editor says about a workflow it just opened when the tab alone does
// not tell: its nodes had no place in the file, or it stands beside the shared
// workflow of a session this person may only view. Loaded when there is
// something to say (useTemplateActions).
import i18n from '../../i18n';
import '../../i18n/locales/en-surfaces/openedWorkflow';
import { toast } from '../../state/notifications';

/**
 * `placed`: how many nodes were given a place. `beside`: the name of the
 * shared workflow on screen that was left as it was, or null.
 */
export function showOpenedNotices(placed: number, beside: string | null): void {
  if (placed > 0) {
    toast.info(i18n.t('openedWorkflow.placedTitle', { count: placed }), { message: i18n.t('openedWorkflow.placedMessage') });
  }
  if (beside !== null) {
    toast.info(i18n.t('openedWorkflow.besideTitle'), { message: i18n.t('openedWorkflow.besideMessage', { workflow: beside }) });
  }
}
