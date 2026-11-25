import type * as Y from 'yjs';
import type { Workflow } from '../types';
import { createRemoteFillFit } from '../utils/cameraPolicy';
import { WorkflowYjsBridge } from './bridge';
import { docToWorkflow, roomWorkflowName, workflowToDoc } from './yjsDoc';

/** How long a first participant who cannot reach the room waits before working in it alone. */
export const SEED_TIMEOUT_MS = 5000;

/** The tab a room is bound to. */
export interface RoomHost {
  /** The room's tab as last rendered, or null once it is closed. */
  getWorkflow: () => Workflow | null;
  /** Puts what the room holds into that tab. */
  applyRemote: (partial: Partial<Workflow>) => void;
  /** Frames the canvas: called once when the room fills a tab that had no nodes. */
  onRemoteFill?: () => void;
  /**
   * The room's name replaces the tab's when the tab adopts the room. False
   * where the tab was just loaded from the saved workflow, whose name is then
   * the newer one and goes to the room instead.
   */
  adoptName: boolean;
}

/**
 * Binds a tab to its room document for as long as that document lives.
 *
 * Whether the tab adopts the room or fills it is decided once: when the
 * room's content has arrived (the first sync), or after SEED_TIMEOUT_MS for a
 * participant who is offline. Deciding earlier, when the socket merely opens,
 * reads an empty document and writes the tab over what the room holds. From
 * then on the bridge stays bound through every reconnect, so edits made while
 * the connection is down are in the document when it returns.
 */
export class RoomSync {
  bridge: WorkflowYjsBridge | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private stopped = false;
  private synced = false;
  private reportFill: ((tabNodes: number, remoteNodes: number) => void) | null = null;

  constructor(
    readonly doc: Y.Doc,
    readonly workflowId: string,
    private host: RoomHost,
  ) {}

  /** `synced`: the room's content is already in the document. */
  start(synced: boolean): void {
    if (synced) this.markSynced();
    else this.timer = setTimeout(() => this.decide(), SEED_TIMEOUT_MS);
  }

  /** The room's content has arrived. */
  markSynced(): void {
    if (this.stopped) return;
    this.decide();
    // Framing is for the workflow that was there on arrival, not for a node a
    // participant adds to an empty room later.
    this.synced = true;
    this.reportFill = null;
  }

  stop(): void {
    this.stopped = true;
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    this.bridge?.unbind();
    this.bridge = null;
  }

  private decide(): void {
    if (this.bridge || this.stopped) return;
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    const { doc, host, workflowId } = this;
    const tab = host.getWorkflow();
    if (!tab) return;
    const tabOf = () => host.getWorkflow();
    if (!this.synced) {
      this.reportFill = createRemoteFillFit(tab.nodes.length === 0, () => host.onRemoteFill?.());
    }
    const roomHasWorkflow = ['nodes', 'edges', 'groups', 'comments'].some(name => doc.getMap(name).size > 0);
    if (roomHasWorkflow) {
      const remote = docToWorkflow(doc);
      this.reportFill?.(tab.nodes.length, remote.nodes.length);
      host.applyRemote({
        id: workflowId,
        name: (host.adoptName && roomWorkflowName(doc)) || tab.name,
        nodes: remote.nodes,
        edges: remote.edges,
        groups: remote.groups,
        parameters: remote.parameters,
        comments: remote.comments,
      });
    } else if (tab.nodes.length > 0) {
      workflowToDoc(tab, doc);
    }
    const bridge = new WorkflowYjsBridge(doc, {
      onNodesChange: nodes => {
        this.reportFill?.(tabOf()?.nodes.length ?? 0, nodes.length);
        host.applyRemote({ nodes });
      },
      onEdgesChange: edges => host.applyRemote({ edges }),
      onGroupsChange: groups => host.applyRemote({ groups }),
      onCommentsChange: comments => host.applyRemote({ comments }),
      onNameChange: name => host.applyRemote({ name }),
      getNodes: () => tabOf()?.nodes ?? [],
      getEdges: () => tabOf()?.edges ?? [],
      getGroups: () => tabOf()?.groups ?? [],
      getComments: () => tabOf()?.comments ?? [],
    });
    bridge.bind();
    this.bridge = bridge;
    if (roomHasWorkflow && !host.adoptName) bridge.onNameChanged(tab.name);
  }
}
