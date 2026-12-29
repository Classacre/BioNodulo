import { templateLinkFillsOpenTab } from '../components/panels/templateReplace';
import { noteForeignContent } from '../features/runs/foreignContent';
import { workflowDocuments } from '../features/workflow/documents';
import type { Workflow } from '../types';
import { createWorkflowId } from '../utils/workflowId';
import { isBlank } from './roomSync';

/** The editor's tabs as far as the collaboration unit reads and changes them. */
export interface TabShell {
  /** The open tabs as last rendered, the place of the one on screen, and the ids of those that hold work not stored yet. */
  getTabs: () => { workflows: Workflow[]; activeIndex: number; unsaved: ReadonlySet<string> };
  /** Changes the tab at a place. */
  updateTab: (index: number, partial: Partial<Workflow>) => void;
  /** Adds a blank tab after the last one, and shows it unless told not to. */
  addTab: (options?: { show?: boolean }) => void;
  showTab: (index: number) => void;
}

export interface JoinedRoom {
  /** What the room's tab starts with (the workflow an invitation handed over); without it the room fills the tab. */
  content?: Workflow;
  /** Whether an open tab with the room's id is the room's tab: one that holds nothing of the person's own. */
  isRoomsTab: (open: Workflow) => boolean;
  /** Other people are in the room of the tab on screen: that tab is theirs too. */
  othersWithTabOnScreen: boolean;
}

/**
 * Brings the workflow of a room that was just joined on screen, under exactly
 * the room's id (a room is named by its workflow's id, so no other id will
 * do), without changing a tab that holds work:
 * - a tab with that id is open: it is shown. If it holds something else than
 *   the room, it first goes on under a new id, with its undo steps, its saved
 *   state and its camera, and the room gets a tab of its own;
 * - else the tab on screen takes the id, when it is blank and untouched (the
 *   rule a template opened from a link has);
 * - else a new tab.
 */
export function openRoomTab(shell: TabShell, id: string, room: JoinedRoom): void {
  workflowDocuments.announceLeave();
  const { workflows, activeIndex, unsaved } = shell.getTabs();
  // Not made here: no queue mode runs it before the person has.
  const content = room.content && { ...room.content, id };
  if (content) noteForeignContent(null, content);
  let open = workflows.findIndex(tab => tab.id === id);
  if (open >= 0 && !room.isRoomsTab(workflows[open])) {
    const kept = createWorkflowId();
    workflowDocuments.rename(id, kept);
    shell.updateTab(open, { id: kept });
    open = -1;
  }
  if (open >= 0) {
    if (content && isBlank(workflows[open])) shell.updateTab(open, content);
    shell.showTab(open);
    return;
  }
  const onScreen = workflows[activeIndex];
  if (onScreen?.id && templateLinkFillsOpenTab(onScreen, unsaved.has(onScreen.id), room.othersWithTabOnScreen)) {
    workflowDocuments.rename(onScreen.id, id);
    shell.updateTab(activeIndex, content ?? { id });
    return;
  }
  // The new tab is the last one: the change that names it runs after the one that adds it.
  shell.addTab();
  shell.updateTab(workflows.length, content ?? { id });
}

/**
 * Opens a workflow, under the id it comes with, in a tab behind the one on
 * screen: what a first sync sets aside when the person keeps both versions.
 */
export function openCopyTab(shell: TabShell, workflow: Workflow & { id: string }): void {
  const { workflows } = shell.getTabs();
  shell.addTab({ show: false });
  // A workflow of its own: in the hosted editor it gets a row of its own.
  shell.updateTab(workflows.length, { ...workflow, cloudPending: undefined, cloudRequestId: undefined });
}
