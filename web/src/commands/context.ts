import { useSyncExternalStore } from 'react';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import type { SampleSheetRun } from '../components/modals/BatchSampleSheetModal';
import type { PanelId } from '../features/panels/panelRegistry';
import type { ClosedTab } from '../features/workflow/closedTabs';
import type { CloudRows } from '../features/workflow/cloudSaveQueue';
import type { RecentWorkflow } from '../state/recentWorkflows';
import type { WorkflowSnippet } from '../state/workflowSnippets';
import type { NodeMetadata, ObjectInfo, Workflow, WorkflowEdge, WorkflowNode } from '../types';
import { isDrawingOnly } from '../utils/drawingOnly';

/** Dialogs a command can open. The shell owns their state. */
export type CommandDialog =
  | 'doctor'
  | 'bulkParams'
  | 'export'
  | 'import'
  | 'shortcuts'
  | 'openWorkflow'
  | 'batchSheet'
  | 'gettingStarted'
  | 'recentlyClosed'
  | 'versions'
  | 'audit';


/** Boolean settings a command can flip. */
export type CommandSetting =
  | 'bionodulo.showMinimap'
  | 'bionodulo.linksHidden'
  | 'bionodulo.snapToGrid'
  | 'bionodulo.viewportLocked'
  | 'bionodulo.cacheEnabled';

/**
 * What commands are allowed to do to the editor. The shell supplies these so a
 * command definition never reaches into component state.
 */
export interface CommandServices {
  /** Run the open workflow; resolves to the ids of the runs it started (none when it started nothing). */
  runWorkflow(): void | Promise<string[]>;
  /** Local editor only: run the open workflow on BioNodulo Cloud (asks for sign-in first). */
  runOnCloud(): void | Promise<void>;
  newWorkflow(): void;
  closeActiveWorkflow(): void | Promise<void>;
  duplicateActiveWorkflow(): void;
  renameActiveWorkflow(name: string): void;
  getActiveWorkflow(): Workflow;
  saveSnippet(): void | Promise<void>;
  /** The saved snippets this editor may use. */
  listSnippets(): WorkflowSnippet[];
  /** Insert a saved snippet at the pointer, as one undo step. */
  insertSnippet(id: string): void;
  clearQueue(): void | Promise<void>;
  clearLogs(): void;
  openDialog(dialog: CommandDialog): void;
  togglePanel(panel: PanelId): void;
  /** Opens the Nodes panel with the caret in its search box. */
  openNodeSearch(): void;
  /** The bottom console (logs, terminal). */
  toggleConsole(): void;
  /** The runs drawer (queue and history). */
  toggleRunsDrawer(): void;
  /** Shows the AI assistant beside the canvas, or closes it. */
  toggleAI(): void;
  toggleFocusMode(): void;
  undo(): void;
  redo(): void;
  /** Whether the open tab has a step to go back to or forward to. */
  canUndo(): boolean;
  canRedo(): boolean;
  toggleSetting(key: CommandSetting): void;
  addNode(meta: NodeMetadata): void;
  nodeCatalog(): ObjectInfo;
  recentWorkflows(): RecentWorkflow[];
  openRecentWorkflow(entry: RecentWorkflow): void | Promise<void>;
  /**
   * Ctrl+S for tab `id`: in the local editor a JSON copy of it is downloaded
   * (the same file as the export); in the cloud editor it is saved now.
   */
  saveCopy(id: string): void | Promise<void>;
  /** The closed tabs that can be opened again, newest first. */
  closedTabs(): readonly ClosedTab[];
  /** Opens a closed tab again: the newest one, or the remembered entry with this key. */
  reopenClosedTab(key?: string): void | Promise<void>;
  /** The ways out of a cloud save that someone else overtook or whose row was deleted, for tab `id`. */
  loadLatest(id: string): void | Promise<void>;
  saveMineAsCopy(id: string): void | Promise<void>;
  /** Opens a workflow the person brought (a file, a share link) in a tab of its own, or into the shared tab it is for. False when it was not opened. */
  importWorkflow(workflow: Workflow): boolean;
  /** The workflow went out whole, in a file that can be imported again: a local tab that holds exactly that is saved. */
  markExported(workflow: Workflow): void;
  /** Runs the open workflow once per row of a sample sheet; resolves to the ids of the runs it started. */
  runSampleSheet(samples: SampleSheetRun[]): Promise<readonly string[]>;
  /**
   * The open workflow's nodes after an edit made from them as shown: what it
   * changed is applied as one undo step, also to the open room, and a node
   * that changed meanwhile keeps its change. An edit inside a group hands over
   * the links as well (writeLevelBack).
   */
  editNodes(nodes: WorkflowNode[], edges?: WorkflowEdge[]): void;
  /** Puts this workflow into the open tab in place of what it holds (a restored version). */
  replaceOpenWorkflow(workflow: Workflow): void;
  /** The hosted editor: the rows its tabs are saved to; null in a local editor. */
  cloudRows(): CloudRows | null;
  /** Opens a cloud workflow of the account in a tab of its own (the hosted editor). */
  openCloudWorkflow(id: string): void;
  /** Creates a cloud workflow of the account in a tab of its own (the hosted editor). */
  newCloudWorkflow(): void;
}

/**
 * The state a command's `when`, `enabled`, `checked` and `run` see. The plain
 * fields are what visibility depends on; `canvas` and `hasSelection` are read
 * at call time because the canvas owns them.
 */
export interface CommandContext {
  /** The cloud editor: there is no local host to run on. */
  editorMode: boolean;
  isDesktop: boolean;
  signedIn: boolean;
  focusMode: boolean;
  /** A run submission request from this editor is in flight (the Run button waits for it). */
  submittingRun: boolean;
  /** A collaboration guest who may only view the open workflow. */
  readOnlyViewer: boolean;
  /**
   * A guest whose editor was served through a host's collaboration tunnel:
   * they edit the shared workflow, and the host's machine is not theirs to use.
   */
  hostGuest?: boolean;
  activeWorkflowId: string | null;
  /** The open workflow has something in the Issues panel; absent reads as nothing. */
  hasIssues?: boolean;
  /**
   * What the open workflow holds, as hasSteps and hasNodes see it: a step,
   * nodes that only draw, or nothing. The rules read the workflow itself; a
   * change of this draws the controls that show them (the Run button) again,
   * so an edit that keeps it draws none of them. Absent reads as unknown.
   */
  openWorkflowHolds?: 'steps' | 'nodes' | 'nothing';
  readonly hasSelection: boolean;
  readonly canvas: WorkflowCanvasRef | null;
  services: CommandServices;
}

/**
 * `when` rule for commands that act on the machine BioNodulo runs on. The
 * cloud editor has no such host, and a guest of someone else's host may not
 * use it, so there they are hidden and their bindings do nothing.
 */
export function hostOnly(ctx: CommandContext): boolean {
  return !ctx.editorMode && !ctx.hostGuest;
}

/** `when` rule for what the host of a room keeps to itself: its files and its assistant. */
export function notHostGuest(ctx: CommandContext): boolean {
  return !ctx.hostGuest;
}

/**
 * `enabled` rule of the commands that submit a run, the same as the Run
 * button's: not while a submission is in flight, never for a view-only guest
 * or a guest of someone else's host.
 */
export function canSubmitRun(ctx: CommandContext): boolean {
  return !ctx.submittingRun && !ctx.readOnlyViewer && !ctx.hostGuest;
}

/**
 * `enabled` rule of the commands that run the open workflow as a whole: it
 * has a step that runs (an empty canvas, or one of notes only, has nothing).
 */
export function hasSteps(ctx: CommandContext): boolean {
  return (ctx.services.getActiveWorkflow().nodes ?? []).some(node => !isDrawingOnly(node));
}

/** `enabled` rule of the commands that act on the whole canvas: it has a node. */
export function hasNodes(ctx: CommandContext): boolean {
  return (ctx.services.getActiveWorkflow().nodes ?? []).length > 0;
}

let current: CommandContext | null = null;
const listeners = new Set<() => void>();

function sameFlags(a: CommandContext, b: CommandContext): boolean {
  return a.editorMode === b.editorMode
    && a.isDesktop === b.isDesktop
    && a.signedIn === b.signedIn
    && a.focusMode === b.focusMode
    && a.submittingRun === b.submittingRun
    && a.readOnlyViewer === b.readOnlyViewer
    && Boolean(a.hostGuest) === Boolean(b.hostGuest)
    && a.activeWorkflowId === b.activeWorkflowId
    && Boolean(a.hasIssues) === Boolean(b.hasIssues)
    && a.openWorkflowHolds === b.openWorkflowHolds;
}

// Descriptors, not values: `canvas` and `hasSelection` are usually getters and
// have to stay live.
function copyInto(target: object, source: CommandContext): CommandContext {
  return Object.defineProperties(target, Object.getOwnPropertyDescriptors(source)) as CommandContext;
}

/**
 * Publish the context (a plain object), or null when the shell goes away. The
 * shell calls this after every commit so `run` always gets its latest handlers.
 *
 * The object handed to commands and subscribers keeps its identity until a
 * plain field changes: a re-render of the shell alone neither re-renders
 * command consumers nor invalidates work they derived from the context.
 */
export function setCommandContext(next: CommandContext | null): void {
  if (current !== null && next !== null && sameFlags(current, next)) {
    copyInto(current, next);
    return;
  }
  if (current === null && next === null) return;
  current = next === null ? null : copyInto({}, next);
  listeners.forEach(listener => listener());
}

/** Null until the shell has mounted. */
export function getCommandContext(): CommandContext | null {
  return current;
}

function subscribeCommandContext(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** The context; re-renders the caller when a plain field changes. */
export function useCommandContext(): CommandContext | null {
  return useSyncExternalStore(subscribeCommandContext, getCommandContext, getCommandContext);
}
