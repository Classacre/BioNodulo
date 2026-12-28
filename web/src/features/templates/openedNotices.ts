// What the editor says about a workflow it just opened when the tab alone does
// not tell: its nodes had no place in the file, passwords were taken out of it
// when it was exported, or it stands beside the shared workflow of a session
// this person may only view. Loaded when there is something to say
// (useTemplateActions).
import i18n from '../../i18n';
import '../../i18n/locales/en-surfaces/openedWorkflow';
import { toast } from '../../state/notifications';
import type { ObjectInfo, Workflow } from '../../types';
import { passwordsToEnter } from '../workflow/withoutPasswords';

/** Places that are named before the rest is counted. */
const NAMED = 6;

/**
 * `placed`: how many nodes were given a place. `beside`: the name of the
 * shared workflow on screen that was left as it was, or null. `opened`: the
 * workflow a person brought, which may lack its passwords.
 */
export function showOpenedNotices(placed: number, beside: string | null, opened: Workflow | null, objectInfo: ObjectInfo): void {
  const places = opened ? passwordsToEnter(opened, objectInfo) : [];
  if (places.length > 0) {
    const listed = places.slice(0, NAMED).join(', ');
    toast.warning(i18n.t('openedWorkflow.passwordsTitle', { count: places.length }), {
      message: i18n.t('openedWorkflow.passwordsMessage', {
        places: places.length > NAMED ? i18n.t('openedWorkflow.andMore', { places: listed, count: places.length - NAMED }) : listed,
      }),
      duration: 0,
    });
  }
  if (placed > 0) {
    toast.info(i18n.t('openedWorkflow.placedTitle', { count: placed }), { message: i18n.t('openedWorkflow.placedMessage') });
  }
  if (beside !== null) {
    toast.info(i18n.t('openedWorkflow.besideTitle'), { message: i18n.t('openedWorkflow.besideMessage', { workflow: beside }) });
  }
}
