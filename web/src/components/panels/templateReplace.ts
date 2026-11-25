import { useCallback, useRef, type RefObject } from 'react';
import { useTranslation } from 'react-i18next';
import { confirmDialog } from '../../state/dialogs';
import { isSubstantiveDraft } from '../../features/workflow/openWorkflow';
import type { TemplateInfo, Workflow } from '../../types';

/** Whose copy a template load overwrites: everyone's in a shared session, or the saved cloud workflow. */
export type TemplateReplaceScope = 'session' | 'cloud';

/**
 * Where loading a template would overwrite work instead of opening it in a new
 * tab. A collaboration session and the hosted editor load a template into the
 * open workflow under the same id; the desktop editor opens a new tab, and an
 * empty workflow has nothing to lose, so both get null.
 */
export function templateReplaceScope({ collabSession, hostedEditor, nodeCount }: {
  collabSession: boolean;
  hostedEditor: boolean;
  nodeCount: number;
}): TemplateReplaceScope | null {
  if (nodeCount === 0) return null;
  if (collabSession) return 'session';
  if (hostedEditor) return 'cloud';
  return null;
}

/**
 * Whether a template opened from a link fills the open tab: only a blank tab
 * that holds nothing of the person's (no nodes, links, frames or parameters,
 * no comments, environment, dependencies or outputs, the default name, nothing
 * unsaved). Anything else, a cloud workflow or unsaved work included, stays as
 * it is and the template opens in a new tab. A blank tab that other people
 * share is theirs too: with someone else in its room the link opens a new tab
 * instead of filling the room for everyone.
 */
export function templateLinkFillsOpenTab(workflow: Workflow, unsaved: boolean, othersInRoom = false): boolean {
  const holds = (value: object | undefined) => Boolean(value) && Object.keys(value!).length > 0;
  return !othersInRoom && !unsaved && !isSubstantiveDraft(workflow) && !workflow.comments?.length
    && !holds(workflow.environment) && !holds(workflow.dependencies) && !holds(workflow.outputs);
}

/**
 * Returns a check to run before a template is loaded: it resolves true when
 * nothing would be overwritten or the user agreed to replace the open
 * workflow, and false when they kept it. While the question is open, further
 * requests (a second click, Enter again) resolve false without asking twice.
 */
export function useConfirmTemplateReplace({ collabSession, hostedEditor, workflowRef }: {
  collabSession: boolean;
  hostedEditor: boolean;
  /** The open workflow as last rendered. */
  workflowRef: RefObject<Workflow>;
}): (template: TemplateInfo) => Promise<boolean> {
  const { t } = useTranslation();
  const askingRef = useRef(false);
  return useCallback(async (template: TemplateInfo) => {
    const workflow = workflowRef.current;
    const scope = templateReplaceScope({ collabSession, hostedEditor, nodeCount: workflow.nodes.length });
    if (!scope) return true;
    if (askingRef.current) return false;
    askingRef.current = true;
    try {
      // The workflow as its tab names it.
      const names = { template: template.name || t('common.untitled'), workflow: workflow.name || t('common.untitled') };
      return await confirmDialog({
        title: t('templates.replaceTitle'),
        message: scope === 'session'
          ? t('templates.replaceSessionMessage', names)
          : t('templates.replaceCloudMessage', names),
        confirmLabel: t('templates.replaceConfirm'),
        tone: 'danger',
      });
    } finally {
      askingRef.current = false;
    }
  }, [collabSession, hostedEditor, workflowRef, t]);
}
