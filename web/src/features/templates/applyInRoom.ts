// Applying the assistant's proposal to a workflow that is open in a shared
// session, or that changed since the message was sent. The proposal is a whole
// workflow, made from the workflow as it was then, and the others work on while
// the model does: in the session, or elsewhere (followSaved.ts). So what the
// proposal changed since then is worked into the workflow as it is now, and
// only that goes to the room. Where both changed
// the same thing the person is asked. A proposal that does not say what it was
// made from can only replace the workflow as a whole.

import { mergeRoomContent } from '../../collab/firstSync';
import type { RoomContent } from '../../collab/yjsDoc';
import { rebaseEdit } from '../../hooks/workflow/rebaseEdit';
import i18n from '../../i18n';
import '../../i18n/locales/en-surfaces/aiWorkflow';
import { getDefaultStore } from 'jotai';
import { collabRoom, collabRoomIdAtom } from '../../state/collabSession';
import { choiceDialog } from '../../state/dialogs';
import type { Workflow, WorkflowEdge, WorkflowNode } from '../../types';
import { saveMarks } from '../auditLog/saveMarks';
import { noteForeignContent } from '../runs/foreignContent';
import { workflowDocuments } from '../workflow/documents';
import { normalizeWorkflow, type OpenWorkflow } from '../workflow/openWorkflow';
import { stableJson } from '../../utils/stableJson';
import { openedAs, sameContent } from '../workflow/roomSteps';

/** The tab, for as long as it is the one on screen and in its room, if it was in one. */
interface RoomTab {
  /** The tab as last drawn, or null once it is another tab's turn or the room was left. */
  current: () => OpenWorkflow | null;
  update: (updater: (workflow: Workflow) => Workflow) => void;
  /** Puts the proposal in the place of what the tab and the room hold. */
  replace: () => void;
}

/** How far a node is opened is a view of it: one opened since is no change that meets the proposal's. */
function unopened(content: RoomContent): RoomContent {
  return { ...content, nodes: content.nodes.map(node => openedAs(node, { ...node, ui: undefined })) };
}

/** The entries of `merged`, each as the tab holds it where it holds the same. */
function withOwnEntries<T extends WorkflowNode | WorkflowEdge>(merged: T[], own: readonly T[]): T[] {
  const held = new Map(own.map(entry => [entry.id, entry]));
  return merged.map(entry => {
    const shown = held.get(entry.id);
    if (!shown) return entry;
    return sameContent(shown, entry) ? shown : openedAs(entry, shown);
  });
}

/**
 * What the proposal changed since `madeFrom`, in the tab as it is now. The
 * room holds the name, the nodes, the links, the comments and the parameters;
 * a proposal that brings no comments or parameters leaves them alone. The rest
 * of the proposal (its description, for one) is this tab's only, and the
 * proposal's.
 */
function workedInto(tab: OpenWorkflow, draft: Workflow, madeFrom: RoomContent, prefer?: 'mine' | 'theirs'): { next: OpenWorkflow; overlaps: number } {
  const proposed = { ...draft, parameters: draft.parameters ?? madeFrom.parameters, comments: draft.comments ?? madeFrom.comments };
  const { merged, overlaps } = mergeRoomContent(unopened(madeFrom), unopened(proposed), unopened({ ...tab, name: tab.name || madeFrom.name }), prefer);
  const orOwn = <T,>(value: T, own: T): T => (stableJson(value ?? []) === stableJson(own ?? []) ? own : value);
  const next = normalizeWorkflow({
    ...tab,
    ...draft,
    id: tab.id,
    name: merged.name,
    nodes: withOwnEntries(merged.nodes, tab.nodes),
    edges: withOwnEntries(merged.edges, tab.edges),
    parameters: orOwn(merged.parameters, tab.parameters),
    comments: orOwn(merged.comments, tab.comments),
  });
  return { next, overlaps };
}

/** Applies the proposal to the tab, and to its room; false when it was not, and nothing changed. */
export async function applyInRoom(roomTab: RoomTab, draft: Workflow, madeFrom?: RoomContent): Promise<boolean> {
  const t = i18n.t.bind(i18n);
  let tab = roomTab.current();
  if (!tab) return false;
  if (!madeFrom) {
    if (collabRoom.current?.othersPresent()) {
      const answer = await choiceDialog({
        title: t('aiWorkflow.sharedApply.replaceTitle'),
        message: t('aiWorkflow.sharedApply.replaceMessage'),
        choices: [
          { value: 'replace', label: t('aiWorkflow.sharedApply.replace'), danger: true },
          { value: 'cancel', label: t('common.cancel'), primary: true },
        ],
      });
      if (answer !== 'replace' || !roomTab.current()) return false;
    }
    roomTab.replace();
    return true;
  }

  let work = workedInto(tab, draft, madeFrom);
  if (work.overlaps > 0) {
    const answer = await choiceDialog({
      title: t('aiWorkflow.sharedApply.overlapTitle'),
      message: t('aiWorkflow.sharedApply.overlapMessage'),
      choices: [
        { value: 'mine', label: t('aiWorkflow.sharedApply.useProposal') },
        { value: 'theirs', label: t('aiWorkflow.sharedApply.keepTheirs'), primary: true },
      ],
    });
    // The others work on while the question is open.
    tab = roomTab.current();
    if (!answer || !tab) return false;
    work = workedInto(tab, draft, madeFrom, answer === 'mine' ? 'mine' : 'theirs');
  }

  const madeOn = tab;
  const { next } = work;
  // The assistant made it: a queue mode does not run it before the person presses Run.
  noteForeignContent(madeOn, next);
  workflowDocuments.setApart(madeOn.id);
  saveMarks.note(madeOn.id, 'assistant');
  workflowDocuments.commitChange(madeOn.id, { nodes: next.nodes, edges: next.edges, parameters: next.parameters });
  roomTab.update(now => ({ ...now, ...rebaseEdit(next, madeOn, now) }));
  // Entry by entry, as any edit: what differs from the tab as drawn is
  // written, so a change that has reached the room and is not drawn here yet
  // stays in it. The room takes a new name from the tab, as it does any rename.
  // A session about another tab has nothing to do with it.
  const room = getDefaultStore().get(collabRoomIdAtom) === madeOn.id ? collabRoom.current : null;
  if (room?.canWrite()) {
    room.onNodesChanged(next.nodes);
    room.onEdgesChanged(next.edges);
    room.onParametersChanged(next.parameters);
    if (next.comments) room.onCommentsChanged(next.comments);
  }
  return true;
}
