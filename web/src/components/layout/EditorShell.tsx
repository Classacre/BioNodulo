// The editor's chrome around the canvas: top bar, workflow tabs, rail, the two
// docks, the console, the status island and the modal hosts. It owns the
// layout (the layout atoms and what is derived from them) and the CSS
// variables the rest of the styles position against; the app supplies data and
// handlers. The shell element is a grid (styles/ux/shell.css): rail, left
// dock, canvas and right dock side by side, the console in a row below them,
// so everything placed in it stays a direct child of the shell element. The
// top bar, the tabs, the rail and the modal host take nothing that changes
// with an edit of the open workflow, so an edit does not draw them.

import '../../styles/ux/shell.css';
import { lazy, Suspense, type ComponentProps, type DragEventHandler, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from 'react';
import { useAtomValue, useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import ErrorBoundary, { LazySurface } from './ErrorBoundary';
import LeftRail from './LeftRail';
import TopBar from './TopBar';
import WorkflowTabs, { type WorkflowTabsProps } from './WorkflowTabs';
import type { RunsDrawerHandlers } from './RunsDrawer';
import DynamicIsland from './status-island/DynamicIsland';
import EmptyCanvasCard from '../canvas/EmptyCanvasCard';
import TransferWindow from '../cloud/TransferWindow';
import { CommandPaletteHost, ConfirmDialogHost } from '../ui';
import { useCommand } from '../../commands/useCommand';
import type { CommentsHost } from '../../features/comments/useWorkflowComments';
import type { InspectorHost } from '../../features/inspector/InspectorPanel';
import { locateNode } from '../../features/issues/locateNode';
import type { RightDock as RightDockId } from '../../features/layout/dockLayout';
import { closeRightDock, hideConsole, rightDockOpener } from '../../features/layout/layoutActions';
import type { ShellLayout } from '../../features/layout/shellLayout';
import { useShellLayout } from '../../features/layout/useShellLayout';
import { useWindowTitle } from '../../features/layout/useWindowTitle';
import { needsAttention } from '../../features/workflow/saveState';
import { ModalHost } from '../../features/modals/ModalHost';
import PanelDock from '../../features/panels/PanelDock';
import type { PanelHostContext } from '../../features/panels/panelRegistry';
import type { Workflow } from '../../types';
import { focusModeAtom } from '../../state/layoutAtoms';
import { selectedNodeIdAtom } from '../../state/uiAtoms';

const AIWorkflowModal = lazy(() => import('../modals/AIWorkflowModal'));
// The Runs panel, the inspector and the console are mounted only while open,
// so their code loads the first time someone opens them.
const RunsDrawer = lazy(() => import('./RunsDrawer'));
const InspectorPanel = lazy(() => import('../../features/inspector/InspectorPanel'));
const BottomConsole = lazy(() => import('./BottomConsole'));
const CommentsPanel = lazy(() => import('../../collab/CommentsPanel'));

export interface EditorShellProps {
  /** Asks the MCP host for full screen, when the editor runs inside one that can give it. */
  onHostFullscreen?: () => void;
  tabs: WorkflowTabsProps;
  /** What the Runs panel can do to a run; the shell opens and closes it. */
  runs: RunsDrawerHandlers;
  /** The workflow canvas. */
  canvas: ReactNode;
  /** The open workflow has no node yet: the canvas shows the ways to start. */
  canvasEmpty: boolean;
  onCanvasDragOver: DragEventHandler<HTMLDivElement>;
  onCanvasDrop: DragEventHandler<HTMLDivElement>;
  console: Omit<ComponentProps<typeof BottomConsole>, 'onClose'>;
  statusIsland: Omit<ComponentProps<typeof DynamicIsland>, 'hidden'>;
  /** What the rail panels show and act on: the open workflow and the catalogue, too, for the assistant and the inspector. */
  panelHost: PanelHostContext;
  /** What the AI assistant does with a workflow it built. */
  applyWorkflow: ComponentProps<typeof AIWorkflowModal>['onApplyWorkflow'];
  comments: CommentsHost;
  /**
   * What features outside the chrome put beside it: the collaboration unit, the
   * DOI upload, and the parts that draw nothing (the queue mode, the keeper of
   * the hosted editor's console lines).
   */
  overlays?: ReactNode;
}

function FocusModeExit() {
  const { t } = useTranslation();
  const focusMode = useCommand('view.focusMode');
  return (
    <button
      type="button"
      className="focus-mode-exit"
      onClick={() => { void focusMode.run(); }}
      title={t('commandPalette.commands.view.exitFocusMode')}
    >
      {t('commandPalette.commands.view.exitFocusMode')} {focusMode.shortcut && <kbd>{focusMode.shortcut}</kbd>}
    </button>
  );
}

/**
 * The control each right-side panel is usually opened from: where focus
 * returns when Escape closes it and the element it was opened from is gone
 * (the collaboration menu that holds Comments and the Run menu that holds
 * History close as they open them).
 */
const RIGHT_DOCK_OPENER: Partial<Record<RightDockId, string>> = {
  runs: '.topbar .run-split-toggle',
  ai: '.topbar .btn-ai',
  comments: '.topbar .collab-badge',
};

/**
 * Where the focus goes when a right-side panel closes from the keyboard: the
 * node the inspector showed, else where the panel was opened from, else the
 * panel's button.
 */
function focusAfterClose(id: RightDockId): void {
  const node = id === 'inspector' ? document.querySelector<HTMLElement>('.react-flow__node.selected') : null;
  const fallback = RIGHT_DOCK_OPENER[id];
  (node ?? rightDockOpener(id) ?? (fallback ? document.querySelector<HTMLElement>(fallback) : null))?.focus({ preventScroll: true });
}

const NO_INSPECTOR_HOST: InspectorHost = { objectInfo: {}, focusNode: () => {} };

export interface RightDockProps {
  dock: ShellLayout['rightDock'];
  /** The assistant is open behind what the right side shows (or behind nothing): kept mounted, out of sight. */
  assistantKept?: boolean;
  /** The widest the assistant's drawer may be: the layout's assistantMaxWidth. */
  assistantMaxWidth?: number;
  runs: EditorShellProps['runs'];
  comments: CommentsHost;
  workflow: Workflow;
  applyWorkflow: EditorShellProps['applyWorkflow'];
  /** The open workflow tabs, and how one is brought on screen: the assistant offers the tab a proposal was made for. */
  tabs?: Pick<EditorShellProps['tabs'], 'tabs' | 'onChange'>;
  aiDrawerRef: (element: HTMLElement | null) => void;
  /** What the inspector reads beyond the canvas. */
  inspector?: InspectorHost;
}

/**
 * The right side of the canvas: the Runs panel, the AI assistant, the
 * comments or the inspector, one at a time (a rail panel docked on the right
 * is the panel dock's). Out of sight when the window has no room for it
 * beside the left panel, it stays mounted, so a draft or a scroll position is kept. An
 * assistant that something else replaced stays mounted too, hidden and inert
 * in an element of its own that takes no column, so its reply finishes and
 * its unsent message waits; it is always the first child, so showing it again
 * keeps the same element and the same chat.
 */
export function RightDock({
  dock, assistantKept = false, assistantMaxWidth, runs, comments, workflow, applyWorkflow, tabs, aiDrawerRef, inspector,
}: RightDockProps) {
  const { t } = useTranslation();
  const setSelectedNodeId = useSetAtom(selectedNodeIdAtom);
  if (!dock && !assistantKept) return null;
  const assistantShown = dock?.id === 'ai';
  const assistantHidden = !assistantShown || dock.collapsed;

  // Escape closes the panel that holds the focus, unless something inside
  // used the key for itself, and gives the focus back (focusAfterClose).
  const escapeCloses = (id: RightDockId) => (event: ReactKeyboardEvent<HTMLDivElement>) => {
    if (event.key !== 'Escape' || event.defaultPrevented || !event.currentTarget.contains(event.target as Node)) return;
    event.preventDefault();
    event.stopPropagation();
    closeRightDock(id);
    focusAfterClose(id);
  };
  const closeInspector = () => {
    closeRightDock('inspector');
    focusAfterClose('inspector');
  };
  const showWorkflow = tabs && ((id: string) => {
    const index = tabs.tabs.findIndex(tab => tab.id === id);
    if (index >= 0) tabs.onChange(index);
  });
  const frame = (id: RightDockId, collapsed: boolean) => ({
    className: `right-dock ${collapsed ? 'is-collapsed' : ''}`,
    'data-dock': id,
    inert: collapsed,
    'aria-hidden': collapsed || undefined,
    onKeyDown: escapeCloses(id),
  });
  const closeAssistant = () => closeRightDock('ai');

  return (
    <>
      {(assistantShown || assistantKept) && (
        <div
          {...(assistantShown
            ? frame('ai', assistantHidden)
            : { className: 'right-dock-kept', inert: true, 'aria-hidden': true })}
        >
          <LazySurface name={t('errorBoundary.dialogName')} onClose={closeAssistant}>
            <AIWorkflowModal
              presentationHidden={assistantHidden}
              drawerRef={aiDrawerRef}
              maxDrawerWidth={assistantMaxWidth}
              workflow={workflow}
              workflowTabs={tabs?.tabs}
              onShowWorkflow={showWorkflow}
              onClose={closeAssistant}
              onApplyWorkflow={applyWorkflow}
              onRetryRun={runs.onRetryRun}
            />
          </LazySurface>
        </div>
      )}
      {dock && dock.id !== 'ai' && (
        <div {...frame(dock.id, dock.collapsed)}>
          {dock.id === 'runs' && (
            <LazySurface name={t('runsDrawer.title')} onClose={() => closeRightDock('runs')}>
              <RunsDrawer open onClose={() => closeRightDock('runs')} {...runs} />
            </LazySurface>
          )}
          {dock.id === 'inspector' && (
            <LazySurface name={t('inspector.title')} onClose={() => closeRightDock('inspector')}>
              <InspectorPanel host={inspector ?? NO_INSPECTOR_HOST} onClose={closeInspector} />
            </LazySurface>
          )}
          {dock.id === 'comments' && (
            <LazySurface name={t('collab.commentsTitle')} onClose={() => closeRightDock('comments')}>
              <CommentsPanel
                workflowId={comments.workflowId}
                comments={comments.comments}
                currentUser={comments.currentUser}
                isOpen
                onClose={() => closeRightDock('comments')}
                onFocusNode={nodeId => {
                  setSelectedNodeId(nodeId);
                  comments.focusNode(nodeId);
                }}
                nodeName={comments.nodeName}
                onAddComment={comments.onAddComment}
                onResolveComment={comments.onResolveComment}
                onDeleteComment={comments.onDeleteComment}
              />
            </LazySurface>
          )}
        </div>
      )}
    </>
  );
}

const focusNode = (nodeId: string) => { void locateNode({ nodeId }); };

export default function EditorShell({
  onHostFullscreen, tabs, runs, canvas, canvasEmpty, onCanvasDragOver, onCanvasDrop, console: consoleProps,
  statusIsland, panelHost, applyWorkflow, comments, overlays,
}: EditorShellProps) {
  const { t } = useTranslation();
  const { layout, className, style, canvasRef, aiDrawerRef } = useShellLayout({ canvasEmpty });
  const focusMode = useAtomValue(focusModeAtom);
  const activeTab = tabs.tabs[tabs.active];
  // The title's dot says what the tab's mark says: its work needs the person.
  useWindowTitle(activeTab?.name ?? t('common.untitled'), Boolean(activeTab && needsAttention(activeTab.save.state)));

  return (
    <div className={className} style={style}>
      <ConfirmDialogHost />
      <CommandPaletteHost />
      <TransferWindow />
      {overlays}

      <TopBar onHostFullscreen={onHostFullscreen} />
      <WorkflowTabs {...tabs} />
      <LeftRail />
      <PanelDock host={panelHost} />

      <div className="main-canvas" ref={canvasRef} onDragOver={onCanvasDragOver} onDrop={onCanvasDrop}>
        {canvas}
        <EmptyCanvasCard empty={canvasEmpty} />
        <DynamicIsland {...statusIsland} hidden={focusMode} />
        {focusMode && <FocusModeExit />}
      </div>

      <RightDock
        dock={layout.rightDock}
        assistantKept={layout.assistantKept}
        assistantMaxWidth={layout.assistantMaxWidth}
        runs={runs}
        comments={comments}
        workflow={panelHost.workflow}
        applyWorkflow={applyWorkflow}
        tabs={tabs}
        aiDrawerRef={aiDrawerRef}
        inspector={{ objectInfo: panelHost.objectInfo, focusNode }}
      />

      {layout.consoleOpen && (
        <ErrorBoundary name="console" variant="inline">
          <Suspense fallback={null}>
            <BottomConsole {...consoleProps} onClose={hideConsole} />
          </Suspense>
        </ErrorBoundary>
      )}

      <ModalHost />
    </div>
  );
}
