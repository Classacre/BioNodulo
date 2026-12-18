// The editor's panels, one descriptor each. A descriptor is all a panel needs:
// the rail renders its button from it, the dock renders its frame and content,
// and the commands module turns it into the toggle command and its default
// key binding. Adding a panel is adding its id and its descriptor here.

import { getDefaultStore } from 'jotai';
import { lazy, type ReactNode } from 'react';
import { getSetting } from '../../settings/store';
import { openPanelsAtom } from '../../state/layoutAtoms';
import { hostOnly, notHostGuest, type CommandContext } from '../../commands/context';
import { useIssuesBadge } from '../issues/issuesStore';
import { captureNodeSearchTyping } from '../nodeSearch/typeahead';
import type { UseClerkAuthResult } from '../../hooks/cloud/useClerkAuth';
import type { CheckpointRecord } from '../../hooks/workflow/useWorkflowRuntimeArtifacts';
import type { NodeMetadata, ObjectInfo, TemplateInfo, Workflow } from '../../types';

const WorkspacePanel = lazy(() => import('../../components/panels/WorkspacePanel'));
const NodeLibraryPanel = lazy(() => import('../../components/panels/NodeLibraryPanel'));
const TemplatesPanel = lazy(() => import('../../components/panels/TemplatesPanel'));
const EnvironmentPanel = lazy(() => import('../../components/panels/EnvironmentPanel'));
const RuntimeArtifactsPanel = lazy(() => import('../../components/panels/RuntimeArtifactsPanel'));
const ComputePanel = lazy(() => import('../../components/panels/ComputePanel'));
const UserPanel = lazy(() => import('../../components/panels/UserPanel'));
const SettingsPanel = lazy(() => import('../../components/panels/SettingsPanel'));
const IssuesPanel = lazy(() => import('../issues/IssuesPanel'));

export type PanelId =
  | 'data'
  | 'nodes'
  | 'templates'
  | 'environments'
  | 'runtimeArtifacts'
  | 'compute'
  | 'user'
  | 'settings'
  | 'issues';

/**
 * Rail sections, top to bottom; a separator goes between two that have
 * buttons. 'status' and 'account' sit at the bottom of the rail, around Help
 * and the console.
 */
export const PANEL_GROUPS = ['workspace', 'host', 'status', 'account'] as const;
export type PanelGroup = (typeof PANEL_GROUPS)[number];

/** What the panels show and act on. The app builds it in one place from its own state. */
export interface PanelHostContext {
  objectInfo: ObjectInfo;
  objectInfoLoading: boolean;
  /** Why the node catalogue could not be loaded, as the user should read it. */
  objectInfoError: string | null;
  retryObjectInfo(): void;
  /** Adds a node of this type to the open workflow, where the user is looking. */
  addNode(meta: NodeMetadata): void;
  /** Registers a generated node type, then adds a node of it. */
  addGeneratedNode(nodeId: string): Promise<void>;
  workflow: Workflow;
  /** Resolves false when the user keeps the open workflow. */
  loadTemplate(template: TemplateInfo): Promise<boolean>;
  importWorkflow(workflow: Workflow): void;
  selectResumeCheckpoint(selection: { label: string; checkpoint: CheckpointRecord }): void;
  clerkAuth: UseClerkAuthResult;
}

/**
 * A rail badge: a count or a short mark, or one drawn in the colour of a
 * problem that stops a run, with what it counts in words for the button's
 * name and tooltip.
 */
export type PanelBadge = number | string | { text: number | string; tone?: 'danger'; label?: string } | null;

/** What the frame a panel is shown in lets the panel do. */
export interface PanelFrame {
  close(): void;
  /** Opens another panel. */
  open(id: PanelId): void;
}

export interface PanelDescriptor {
  id: PanelId;
  /**
   * The panel's one name: the rail button, the More menu, the panel's header,
   * the loading spinner, the resize handle. Its command title names it too.
   */
  titleKey: string;
  /** The toggle command's name in the palette and the shortcuts editor. */
  commandTitleKey: string;
  /**
   * Extra words the palette finds the toggle command by, in any language: a
   * name the panel had before keeps finding it.
   */
  keywords?: string[];
  /** A name in the ui/Icon registry. */
  icon: string;
  group: PanelGroup;
  /** Place within the group, ascending. */
  order: number;
  /**
   * The command that toggles the panel. The id is the key under which a user's
   * own key binding is stored, so an existing one is never renamed.
   */
  commandId: string;
  /** `Mod` is Cmd on Apple platforms and Ctrl elsewhere. */
  defaultBinding?: string;
  /** False hides the rail button and makes the command and its binding inert. */
  when?(ctx: CommandContext): boolean;
  /**
   * 'more' lists the panel in the rail's More menu instead of giving it a
   * button; it then has a button while it is open or the user keeps it in the
   * rail. Default 'primary'.
   */
  rail?: 'primary' | 'more';
  /**
   * A count or a short mark on the rail button; null shows none. Called as a
   * hook on every render of the button, so it may subscribe to the atoms it
   * counts.
   */
  useBadge?(): PanelBadge;
  /**
   * 'dock' (default): shown beside the canvas, docked left or right or
   * floating, several at once. 'dialog': the panel renders its own dialog;
   * opening any panel closes it.
   */
  frame?: 'dock' | 'dialog';
  /** Runs as the panel is asked to open, before its code may have loaded. */
  beforeOpen?(): void;
  render(host: PanelHostContext, frame: PanelFrame): ReactNode;
}

export const PANELS: readonly PanelDescriptor[] = [
  {
    id: 'nodes',
    titleKey: 'panels.nodes',
    commandTitleKey: 'commandPalette.commands.rail.nodes',
    keywords: ['node library', 'biblioteca de nodos'],
    icon: 'nodeGraph',
    group: 'workspace',
    order: 10,
    commandId: 'rail.nodes',
    defaultBinding: 'Mod+2',
    // The panel's code may still be loading; what the user types meanwhile becomes its query.
    beforeOpen: captureNodeSearchTyping,
    render: (host, frame) => {
      // Off by default: someone assembling a pipeline usually adds several
      // nodes in a row. Read when a node is added, so a change applies at once.
      const closeAfterAdd = () => {
        if (getSetting('bionodulo.nodeLibrary.closeAfterAdd')) frame.close();
      };
      return (
        <NodeLibraryPanel
          objectInfo={host.objectInfo}
          loading={host.objectInfoLoading}
          error={host.objectInfoError}
          onRetry={host.retryObjectInfo}
          onAddNode={meta => { host.addNode(meta); closeAfterAdd(); }}
          onAddGeneratedNode={async nodeId => { await host.addGeneratedNode(nodeId); closeAfterAdd(); }}
          onClose={frame.close}
        />
      );
    },
  },
  {
    id: 'templates',
    titleKey: 'panels.templates',
    commandTitleKey: 'commandPalette.commands.rail.templates',
    icon: 'template',
    group: 'workspace',
    order: 20,
    commandId: 'rail.templates',
    defaultBinding: 'Mod+3',
    frame: 'dialog',
    render: (host, frame) => (
      <TemplatesPanel onClose={frame.close} onLoadTemplate={host.loadTemplate} objectInfo={host.objectInfo} />
    ),
  },
  {
    // The files of the workspace folder and of the cloud account. The ids
    // keep the panel's first name: stored key bindings refer to rail.workspace.
    id: 'data',
    titleKey: 'panels.workspace',
    commandTitleKey: 'commandPalette.commands.rail.workspace',
    keywords: ['workspace'],
    icon: 'folder',
    group: 'workspace',
    order: 30,
    commandId: 'rail.workspace',
    defaultBinding: 'Mod+1',
    when: notHostGuest,
    render: (host, frame) => (
      <WorkspacePanel onClose={frame.close} onOpenSettings={() => frame.open('settings')} onImportWorkflow={host.importWorkflow} />
    ),
  },
  {
    // The environment manager and the runtime artifacts are state of the local
    // machine, which the cloud editor does not have.
    id: 'environments',
    titleKey: 'panels.environment',
    commandTitleKey: 'commandPalette.commands.rail.environment',
    keywords: ['environments', 'entornos'],
    icon: 'dna',
    group: 'host',
    order: 10,
    commandId: 'rail.environment',
    defaultBinding: 'Mod+4',
    when: hostOnly,
    rail: 'more',
    render: (_host, frame) => <EnvironmentPanel onClose={frame.close} />,
  },
  {
    id: 'runtimeArtifacts',
    titleKey: 'panels.runtimeArtifacts',
    commandTitleKey: 'commandPalette.commands.rail.runtimeArtifacts',
    keywords: ['artefactos runtime'],
    icon: 'activity',
    group: 'host',
    order: 20,
    commandId: 'rail.runtimeArtifacts',
    when: hostOnly,
    rail: 'more',
    render: (host, frame) => (
      <RuntimeArtifactsPanel onClose={frame.close} onResumeCheckpointSelect={host.selectResumeCheckpoint} />
    ),
  },
  {
    // Cloud compute needs an account.
    id: 'compute',
    titleKey: 'panels.compute',
    commandTitleKey: 'commandPalette.commands.rail.compute',
    icon: 'cpu',
    group: 'account',
    order: 10,
    commandId: 'rail.compute',
    when: ctx => ctx.signedIn,
    rail: 'more',
    render: (host, frame) => (
      <ComputePanel onClose={frame.close} nodes={host.workflow.nodes} edges={host.workflow.edges} objectInfo={host.objectInfo} />
    ),
  },
  {
    // Only while there is something to show: what would stop a run, or what
    // stopped the last one. Opened by the run gate when Run is refused. An
    // open panel keeps its button when its last issue is fixed (it says
    // there is nothing left), so it can be closed where it was opened.
    id: 'issues',
    titleKey: 'panels.issues',
    commandTitleKey: 'commandPalette.commands.issues.toggle',
    keywords: ['problems', 'errors', 'doctor', 'problemas', 'errores'],
    icon: 'warning',
    group: 'status',
    order: 10,
    commandId: 'issues.toggle',
    when: ctx => Boolean(ctx.hasIssues) || getDefaultStore().get(openPanelsAtom).includes('issues'),
    useBadge: useIssuesBadge,
    render: (_host, frame) => <IssuesPanel onClose={frame.close} />,
  },
  {
    // Always offered: this panel is where a local user signs in.
    id: 'user',
    titleKey: 'panels.account',
    commandTitleKey: 'commandPalette.commands.rail.account',
    icon: 'user',
    group: 'account',
    order: 20,
    commandId: 'rail.account',
    render: (host, frame) => <UserPanel onClose={frame.close} clerkAuth={host.clerkAuth} />,
  },
  {
    id: 'settings',
    titleKey: 'panels.settings',
    commandTitleKey: 'commandPalette.commands.settings.toggle',
    icon: 'settings',
    group: 'account',
    order: 30,
    commandId: 'settings.toggle',
    defaultBinding: 'Mod+,',
    frame: 'dialog',
    render: (host, frame) => <SettingsPanel onClose={frame.close} workflowId={host.workflow.id ?? ''} />,
  },
];

const PANELS_BY_ID = new Map(PANELS.map(panel => [panel.id, panel]));

export function getPanel(id: PanelId): PanelDescriptor {
  const panel = PANELS_BY_ID.get(id);
  if (!panel) throw new Error(`Unknown panel "${id}"`);
  return panel;
}

export function isDialogPanel(id: PanelId): boolean {
  return getPanel(id).frame === 'dialog';
}

/** In rail order: by group, then by `order` within the group. */
export function railOrder(panels: readonly PanelDescriptor[]): PanelDescriptor[] {
  return [...panels].sort((a, b) =>
    PANEL_GROUPS.indexOf(a.group) - PANEL_GROUPS.indexOf(b.group) || a.order - b.order);
}
