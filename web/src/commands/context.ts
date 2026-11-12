import { useSyncExternalStore } from 'react';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import type { RailTab } from '../components/layout/LeftRail';
import type { RecentWorkflow } from '../state/recentWorkflows';
import type { NodeMetadata, ObjectInfo, Workflow } from '../types';

/** Dialogs a command can open. The shell owns their state. */
export type CommandDialog =
  | 'doctor'
  | 'bulkParams'
  | 'export'
  | 'import'
  | 'shortcuts'
  | 'openWorkflow'
  | 'batchSheet'
  | 'gettingStarted';

/** Rail panels a command can toggle. The console is not a panel: see `toggleConsole`. */
export type CommandPanel = Exclude<RailTab, null | 'console'>;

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
  runWorkflow(): void | Promise<void>;
  newWorkflow(): void;
  closeActiveWorkflow(): void | Promise<void>;
  duplicateActiveWorkflow(): void;
  renameActiveWorkflow(name: string): void;
  getActiveWorkflow(): Workflow;
  saveSnippet(): void | Promise<void>;
  insertSnippet(): void | Promise<void>;
  clearQueue(): void | Promise<void>;
  clearLogs(): void;
  openDialog(dialog: CommandDialog): void;
  togglePanel(panel: CommandPanel): void;
  /** Opens the Nodes panel with the caret in its search box. */
  openNodeSearch(): void;
  /** The bottom console (logs, terminal). */
  toggleConsole(): void;
  /** The runs drawer (queue and history). */
  toggleRunsDrawer(): void;
  openAI(): void;
  toggleFocusMode(): void;
  undo(): void;
  redo(): void;
  toggleSetting(key: CommandSetting): void;
  addNode(meta: NodeMetadata): void;
  nodeCatalog(): ObjectInfo;
  recentWorkflows(): RecentWorkflow[];
  openRecentWorkflow(entry: RecentWorkflow): void | Promise<void>;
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
  /** A run is being submitted from this editor (the Run button shows Running). */
  isRunning: boolean;
  /** A collaboration guest who may only view the open workflow. */
  readOnlyViewer: boolean;
  activeWorkflowId: string | null;
  readonly hasSelection: boolean;
  readonly canvas: WorkflowCanvasRef | null;
  services: CommandServices;
}

/**
 * `when` rule for commands that act on the machine BioNodulo runs on. The
 * cloud editor has no such host, so there they are hidden and their bindings
 * do nothing.
 */
export function hostOnly(ctx: CommandContext): boolean {
  return !ctx.editorMode;
}

/**
 * `enabled` rule of the commands that submit a run, the same as the Run
 * button's: not while a submission is in flight, never for a view-only guest.
 */
export function canSubmitRun(ctx: CommandContext): boolean {
  return !ctx.isRunning && !ctx.readOnlyViewer;
}

let current: CommandContext | null = null;
const listeners = new Set<() => void>();

function sameFlags(a: CommandContext, b: CommandContext): boolean {
  return a.editorMode === b.editorMode
    && a.isDesktop === b.isDesktop
    && a.signedIn === b.signedIn
    && a.focusMode === b.focusMode
    && a.isRunning === b.isRunning
    && a.readOnlyViewer === b.readOnlyViewer
    && a.activeWorkflowId === b.activeWorkflowId;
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
