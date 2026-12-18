// What the commands (keys, palette, menus, rail and toolbar buttons) and the
// modals may do to the editor, published as the command context after every
// commit: a command always runs this render's handlers. The built-in commands,
// the palette providers and the one key listener live as long as the shell.
import { useLayoutEffect, useRef } from 'react';
import { getDefaultStore, useAtomValue } from 'jotai';
import { getCommandContext, setCommandContext, type CommandDialog, type CommandServices } from '../commands/context';
import { installAppCommands } from '../commands/definitions';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import { issueCountAtom } from '../features/issues/issuesStore';
import {
  openNodeSearch, toggleAIDrawer, toggleConsole, toggleFocusMode, togglePanel, toggleRunsDrawer,
} from '../features/layout/layoutActions';
import { openModal } from '../features/modals/modalRegistry';
import { getClosedTabs } from '../features/workflow/closedTabs';
import { getSetting, setSetting } from '../settings/store';
import { focusModeAtom } from '../state/layoutAtoms';
import { getRecentWorkflows } from '../state/recentWorkflows';
import { runSubmittingAtom } from '../state/runAtoms';
import type { BrowserStorageScope } from '../utils/browserStorageScope';
import { isDesktopApp } from '../utils/appUpdate';
import { isDrawingOnly } from '../utils/drawingOnly';
import type { Workflow } from '../types';

/** What the shell hands the commands: its state now, and the services its slices offer. */
export interface CommandHost {
  editorMode: boolean;
  signedIn: boolean;
  /** A collaboration guest who may only view the open workflow. */
  readOnlyViewer: boolean;
  hostGuest: boolean;
  workflow: Workflow;
  canvasRef: { readonly current: WorkflowCanvasRef | null };
  storageScope: BrowserStorageScope;
  /** Every service but the ones the host builds from the fields above. */
  services: Omit<CommandServices, 'openDialog' | 'getActiveWorkflow' | 'recentWorkflows' | 'closedTabs' | 'togglePanel'
    | 'openNodeSearch' | 'toggleConsole' | 'toggleRunsDrawer' | 'toggleAI' | 'toggleFocusMode' | 'toggleSetting'>;
}

const store = getDefaultStore();

export function useCommandHost({
  editorMode, signedIn, readOnlyViewer, hostGuest, workflow, canvasRef, storageScope, services,
}: CommandHost): void {
  const focusMode = useAtomValue(focusModeAtom);
  const hasIssues = useAtomValue(issueCountAtom) > 0;

  const openDialog = (dialog: CommandDialog) => {
    if (dialog === 'bulkParams') openModal('bulkParams', { nodeIds: canvasRef.current?.getSelectedNodeIds() ?? [] });
    // The picker lists cloud workflows: there are none to list on a local host.
    else if (dialog !== 'openWorkflow' || editorMode) openModal(dialog);
  };
  const all: CommandServices = {
    ...services,
    openDialog,
    getActiveWorkflow: () => workflow,
    recentWorkflows: () => getRecentWorkflows(storageScope),
    closedTabs: () => getClosedTabs(storageScope),
    // The layout's own actions: the console and the runs drawer are atoms the
    // shell renders from.
    togglePanel,
    openNodeSearch,
    toggleConsole,
    toggleRunsDrawer,
    toggleAI: toggleAIDrawer,
    toggleFocusMode,
    toggleSetting: key => setSetting(key, !getSetting(key)),
  };
  const openWorkflowHolds = workflow.nodes.some(node => !isDrawingOnly(node)) ? 'steps' as const
    : workflow.nodes.length > 0 ? 'nodes' as const : 'nothing' as const;
  const plain = {
    editorMode, signedIn, focusMode, readOnlyViewer, hostGuest, activeWorkflowId: workflow.id ?? null, hasIssues, openWorkflowHolds,
  };
  const latest = useRef({ plain, services: all });
  latest.current = { plain, services: all };

  // A run going out is not a render of the shell: the context reads it from
  // the run state when it is published, and is published again when it changes.
  const publish = useRef(() => {
    const { plain: now, services: offered } = latest.current;
    setCommandContext({
      ...now,
      isDesktop: isDesktopApp(),
      submittingRun: store.get(runSubmittingAtom),
      get hasSelection() { return (canvasRef.current?.getSelectedNodeIds().length ?? 0) > 0; },
      get canvas() { return canvasRef.current; },
      services: offered,
    });
  });
  useLayoutEffect(() => { publish.current(); });
  useLayoutEffect(() => store.sub(runSubmittingAtom, () => {
    if (getCommandContext()) publish.current();
  }), []);

  useLayoutEffect(() => {
    const uninstall = installAppCommands();
    return () => {
      uninstall();
      setCommandContext(null);
    };
  }, []);
}
