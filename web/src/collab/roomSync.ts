import type * as Y from 'yjs';
import type { WorkflowRow } from '@bionodulo/contract';
import { rowToWorkflow } from '../api/website';
import { withoutParent } from '../components/canvas/model/groups';
import type { WorkflowDocuments } from '../features/workflow/documents';
import { stableJson, workflowSaveKey } from '../features/workflow/openWorkflow';
import { logError } from '../state/logging';
import type { Workflow, WorkflowNode } from '../types';
import { createRemoteFillFit } from '../utils/cameraPolicy';
import { WorkflowYjsBridge } from './bridge';
import {
  decideFirstSync, mergeRoomContent, type FirstSyncFacts, type RoomAnswer, type RoomQuestion, type RoomRole,
} from './firstSync';
import {
  docContentId, docToWorkflow, isRoomEmpty, moveLegacyGroupsIntoNodes, readRoomStamp, roomContentId, roomWorkflowName,
  workflowToDoc, type RoomContent,
} from './yjsDoc';

/** The tab a room is bound to, and what is known about the two. */
export interface RoomHost {
  /** The room's tab as last rendered, or null once it is closed. */
  getWorkflow: () => Workflow | null;
  /**
   * What an invitation handed the tab when it was opened for this room, if it
   * was: the state edits made before the room opened were made from. Without
   * it, the tab as it is when the room opens.
   */
  openedWith?: () => Workflow | null;
  /**
   * Puts what the room holds into that tab: `change` is applied to the tab as
   * it is when the change lands, which may hold changes not drawn yet.
   */
  applyRemote: (change: (tab: Workflow) => Partial<Workflow>) => void;
  /** Frames the canvas: called once when the room fills a tab that had no nodes. */
  onRemoteFill?: () => void;
  role: () => RoomRole;
  /** False for a viewer, who cannot change the room. */
  canWrite: () => boolean;
  /** How many other people are in the room now; null when that cannot be told. */
  countOthers: () => Promise<number | null> | number | null;
  /**
   * A team member's tab against its saved row: what the row holds, at which
   * revision, and whether the tab holds anything unsaved. Null without a row.
   */
  savedBase: () => { content: RoomContent; revision: string | undefined; dirty: boolean } | null;
  /** roomContentId of the tab when it last held what this room held, if this editor remembers. */
  matched: () => string | undefined;
  /**
   * The tab leaves the room holding this content (roomContentId), or null
   * when it holds edits the room may never have got.
   */
  noteMatched: (content: string | null) => void;
  /** The tab's content is about to be replaced: what it holds becomes an undo step. */
  beforeReplace: () => void;
  ask: (question: RoomQuestion) => Promise<RoomAnswer>;
  /**
   * A question waits for an answer (true): from the moment it is asked, and
   * on after it was closed without one. Or none waits any more (false). While
   * one waits the tab goes on beside the room, not in it.
   */
  onUnanswered?: (waiting: boolean) => void;
  /** Opens this content as a workflow of its own, in a tab that does not come on screen. */
  keepCopy: (workflow: Workflow, of: 'mine' | 'session') => void;
  /** The tab and the room hold the same from here on. */
  onBound?: () => void;
}

/** The workflow a save key (workflowSaveKey) was made of, as a row holding it would be read. It has no id. */
export function workflowOfSaveKey(saveKey: string): Workflow {
  const saved = JSON.parse(saveKey) as { name: string; description: string | null; definition: WorkflowRow['definition'] };
  return rowToWorkflow({ id: '', name: saved.name, description: saved.description, definition: saved.definition });
}

/**
 * A tab against the saved state of its cloud row, as `documents` keeps it:
 * what the row holds, at which revision, and whether the tab holds anything
 * unsaved (a tab in conflict does). Null for a tab without a row.
 */
export function rowBase(documents: WorkflowDocuments, id: string, tab: Workflow | null): ReturnType<RoomHost['savedBase']> {
  const baseline = documents.baseline(id);
  if (!baseline?.savedKey || !tab) return null;
  return {
    content: workflowOfSaveKey(baseline.savedKey),
    revision: baseline.updatedAt,
    dirty: baseline.conflict || baseline.savedKey !== workflowSaveKey(tab),
  };
}

/** Whether a tab holds nothing a room could hold: no nodes (frames are nodes), links, comments or parameters. */
export function isBlank(workflow: Workflow): boolean {
  return workflow.nodes.length === 0 && workflow.edges.length === 0
    && !workflow.comments?.length && !workflow.parameters?.length;
}

/**
 * Binds a tab to its room document for as long as that document lives.
 *
 * Until the room's content has arrived for the first time the tab is not
 * bound: the person works on it as on any tab, and nothing is written into
 * the document, however long the connection takes. At that first sync the two
 * are compared and what happens is decided once (firstSync.ts). From then on
 * the bridge stays bound, through every reconnect and while another tab is on
 * screen, so later meetings of the document and the room are merges of edits
 * and never a new decision, and edits made while the connection is down are
 * in the room when it returns.
 */
export class RoomSync {
  bridge: WorkflowYjsBridge | null = null;
  private state: 'waiting' | 'deciding' | 'asking' | 'bound' | 'stopped' = 'waiting';
  private questionOpen = false;
  // The tab as it was when the room was opened: what it held before any edit
  // made while waiting for the room.
  private startTab: Workflow | null = null;
  private connected = false;
  private unsent = false;

  constructor(
    readonly doc: Y.Doc,
    readonly workflowId: string,
    private host: RoomHost,
  ) {}

  /** The tab and the room hold the same and follow each other. */
  get bound(): boolean {
    return this.state === 'bound';
  }

  /** `synced`: the room's content is already in the document. */
  start(synced: boolean): void {
    this.startTab = this.host.openedWith?.() ?? this.host.getWorkflow();
    if (synced) this.markSynced();
  }

  /** The room's content has arrived. */
  markSynced(): void {
    if (this.state === 'waiting') this.decide();
  }

  /**
   * The tab is back on screen. A question that was closed without an answer
   * is asked again. A bound tab that was changed while it was away (renamed
   * from the tab strip, a newer revision loaded into it) holds something its
   * document does not: the document takes it like any edit made offline, so
   * the two are the same again before the room is met.
   */
  resume(): void {
    if (this.state === 'asking' && !this.questionOpen) this.decide();
    if (this.state !== 'bound' || !this.host.canWrite()) return;
    const tab = this.host.getWorkflow();
    if (!tab || roomContentId(tab) === docContentId(this.doc, tab)) return;
    workflowToDoc(tab, this.doc);
    this.noteLocalEdit();
  }

  /** Whether the room's socket is open. Edits handed over while it is not are in the document only. */
  noteConnection(connected: boolean): void {
    this.connected = connected;
    if (connected) this.unsent = false;
  }

  /** An edit of this person went into the document. */
  noteLocalEdit(): void {
    if (!this.connected) this.unsent = true;
  }

  /**
   * Notes what the tab and the room agree on now, for the next time they
   * meet: when the document is dropped, and when the page goes away. Nothing
   * is agreed while the document holds edits the room may never have got.
   */
  remember(): void {
    if (this.state !== 'bound') return;
    this.host.noteMatched(this.unsent ? null : docContentId(this.doc, this.host.getWorkflow() ?? { name: '', parameters: [] }));
  }

  stop(): void {
    if (this.state === 'stopped') return;
    if (this.state === 'asking') this.host.onUnanswered?.(false);
    this.remember();
    this.state = 'stopped';
    this.bridge?.unbind();
    this.bridge = null;
  }

  private decide(): void {
    this.state = 'deciding';
    // Where the room itself says who is in it the answer is there already and
    // the decision is made at once; the app's backend has to be asked.
    let others: ReturnType<RoomHost['countOthers']> = null;
    try {
      others = this.host.countOthers();
    } catch { /* not known */ }
    if (others instanceof Promise) others.then(count => this.settle(count), () => this.settle(null));
    else this.settle(others);
  }

  /** Decides and acts. Something that goes wrong leaves the tab unbound, to be tried again when it is back on screen. */
  private settle(others: number | null): void {
    this.decideWith(others).catch((error: unknown) => {
      logError('collab.room.firstSync', error);
      if (this.state === 'deciding') this.state = 'asking';
    });
  }

  private async decideWith(others: number | null): Promise<void> {
    if (this.stopped) return;
    const tab = this.host.getWorkflow();
    if (!tab) {
      // The tab was closed while the room was on its way.
      this.state = 'waiting';
      return;
    }
    const facts = this.facts(tab, others);
    switch (decideFirstSync(facts)) {
      case 'bind':
        return this.bind();
      case 'push':
        return this.push(tab);
      case 'adopt':
        return this.adopt(tab);
      case 'merge':
        return this.merge(tab);
      case 'askSaved':
        return this.answer('saved', await this.ask({ kind: 'saved', workflowName: tab.name }));
      case 'askSession':
        return this.answer('session', await this.ask({ kind: 'session', workflowName: tab.name }));
    }
  }

  private get stopped(): boolean {
    return this.state === 'stopped';
  }

  /** The state the tab's own changes were made from, when that is known. */
  private base(tabContent: string): { content: RoomContent | null; changed: boolean; revision?: string } {
    if (this.host.role() === 'cloudMember') {
      const saved = this.host.savedBase();
      return saved ? { content: saved.content, changed: saved.dirty, revision: saved.revision } : { content: null, changed: true };
    }
    // Everyone else: what the tab held when the room was opened, if that was
    // something the room held too (nothing at all, what the invitation handed
    // over, or what the tab held when it last matched this room).
    const start = this.startTab;
    if (!start) return { content: null, changed: true };
    const startContent = roomContentId(start);
    const shared = isBlank(start) || this.host.role() === 'cloudGuest' || this.host.matched() === startContent;
    return shared ? { content: start, changed: startContent !== tabContent } : { content: null, changed: true };
  }

  private facts(tab: Workflow, others: number | null): FirstSyncFacts {
    const tabContent = roomContentId(tab);
    const base = this.base(tabContent);
    return {
      role: this.host.role(),
      canWrite: this.host.canWrite(),
      others: others ?? 1,
      roomEmpty: isRoomEmpty(this.doc),
      roomContent: docContentId(this.doc, tab),
      tabContent,
      tabBlank: isBlank(tab),
      tabChanged: base.changed,
      hasBase: base.content !== null,
      stamp: readRoomStamp(this.doc),
      tabRevision: base.revision,
    };
  }

  private async ask(question: RoomQuestion): Promise<RoomAnswer> {
    this.state = 'asking';
    this.questionOpen = true;
    // Said when the question opens, not when it is closed: whoever treats the
    // tab as part of its room stops doing so before anyone in the room can
    // save something the tab does not hold.
    this.host.onUnanswered?.(true);
    try {
      const answer = await this.host.ask(question);
      this.host.onUnanswered?.(!answer);
      return answer;
    } finally {
      this.questionOpen = false;
    }
  }

  /** Acts on the answer to a question of this kind, with the tab and the room as they are by now. */
  private answer(asked: 'saved' | 'session', answer: RoomAnswer): void {
    if (this.stopped || !answer) return;
    const tab = this.host.getWorkflow();
    if (!tab) return;
    if (answer === 'mine') return this.push(tab);
    if (answer === 'both') {
      this.host.keepCopy({ ...tab, ...this.roomContent(tab) }, 'session');
      return this.push(tab);
    }
    // Asked 'session', what the tab held stays as a copy. Asked 'saved', the
    // session's version replaces the saved one: 'both' is the answer that keeps the two.
    if (asked === 'session') this.host.keepCopy(tab, 'mine');
    return this.adopt(tab);
  }

  /** What the room holds, with this editor's catalogue entries on the nodes it knows. */
  private roomContent(tab: Workflow): RoomContent {
    const remote = docToWorkflow(this.doc);
    const own = new Map(tab.nodes.map(node => [node.id, node]));
    const nodes = remote.nodes.map((node): WorkflowNode => {
      const info = own.get(node.id)?.node_info;
      return info ? { ...node, node_info: info } : node;
    });
    return {
      name: roomWorkflowName(this.doc) ?? tab.name,
      nodes,
      edges: remote.edges,
      // No parameters in the room means nobody has said, not none.
      parameters: remote.parameters ?? tab.parameters,
      comments: remote.comments,
    };
  }

  private push(tab: Workflow): void {
    workflowToDoc(tab, this.doc);
    this.bind();
  }

  private adopt(tab: Workflow): void {
    // An empty room is taken as it is, without a write: whoever fills it
    // names it, and a name written here would meet theirs as a concurrent write.
    const filled = !isRoomEmpty(this.doc);
    this.replaceTab(tab, this.roomContent(tab));
    this.bind(filled);
  }

  private async merge(tab: Workflow): Promise<void> {
    const base = this.base(roomContentId(tab)).content;
    if (!base) return this.adopt(tab);
    let result = mergeRoomContent(base, tab, this.roomContent(tab));
    if (result.overlaps > 0) {
      const answer = await this.ask({ kind: 'overlap', workflowName: tab.name });
      if (this.stopped || !answer) return;
      // Both sides may have moved while the question was open.
      const now = this.host.getWorkflow();
      if (!now) return;
      tab = now;
      result = mergeRoomContent(base, tab, this.roomContent(tab), answer === 'theirs' ? 'theirs' : 'mine');
    }
    if (roomContentId(result.merged) !== roomContentId(tab)) this.replaceTab(tab, result.merged);
    workflowToDoc({ ...tab, ...result.merged }, this.doc);
    this.bind();
  }

  private replaceTab(tab: Workflow, content: RoomContent): void {
    // Nothing of the person's is replaced in an empty tab, and an undo step
    // back to it would empty the room for everyone.
    if (!isBlank(tab)) this.host.beforeReplace();
    if (tab.nodes.length === 0) createRemoteFillFit(true, () => this.host.onRemoteFill?.())(0, content.nodes.length);
    this.host.applyRemote(() => content);
  }

  /** `completeRoom`: a room without a name or parameters gets the tab's. */
  private bind(completeRoom = true): void {
    const { doc, host } = this;
    const tabOf = () => host.getWorkflow();
    const bridge = new WorkflowYjsBridge(doc, {
      onNodesChange: update => host.applyRemote(tab => ({ nodes: update(tab.nodes) })),
      onEdgesChange: update => host.applyRemote(tab => ({ edges: update(tab.edges) })),
      onCommentsChange: update => host.applyRemote(tab => ({ comments: update(tab.comments ?? []) })),
      onNameChange: name => host.applyRemote(() => ({ name })),
      onParametersChange: parameters => host.applyRemote(() => ({ parameters })),
      onLegacyGroups: () => this.takeLegacyGroups(),
      getNodes: () => tabOf()?.nodes ?? [],
      getEdges: () => tabOf()?.edges ?? [],
      getComments: () => tabOf()?.comments ?? [],
      getParameters: () => tabOf()?.parameters,
    });
    bridge.bind();
    this.bridge = bridge;
    this.state = 'bound';
    this.startTab = null;
    const tab = tabOf();
    if (tab && completeRoom && host.canWrite()) {
      // A room that never held a name or parameters gets the tab's. Only then:
      // the tab as last rendered may not show yet what it has just taken.
      if (!roomWorkflowName(doc)) bridge.onNameChanged(tab.name);
      if (!doc.getMap('meta').has('parameters')) bridge.onParametersChanged(tab.parameters);
    }
    this.takeLegacyGroups();
    host.onBound?.();
  }

  /**
   * Groups an older editor keeps in the room become frames among its nodes:
   * whoever may write the room moves them there, and every bound tab takes
   * the frames from the nodes map. A viewer, who may not, draws them as
   * frames in its own tab until someone who may does, and those frames follow
   * their groups: a group the older editor renames, recolours, moves or
   * resizes is drawn as it is now, with the nodes that lie on it now.
   */
  private takeLegacyGroups(): void {
    if (this.state !== 'bound') return;
    if (this.host.canWrite()) {
      moveLegacyGroupsIntoNodes(this.doc);
      return;
    }
    const read = docToWorkflow(this.doc).nodes;
    // The frames that stand for groups are the ones the room's nodes do not hold.
    const stored = this.doc.getMap('nodes');
    const frames = new Map(read.filter(node => node.type === 'group' && !stored.has(node.id)).map(frame => [frame.id, frame]));
    if (frames.size === 0) return;
    const parentOf = new Map(read.map(node => [node.id, node.parentId]));
    const look = (frame: WorkflowNode) => stableJson([frame.position, frame.ui]);
    /** The tab's nodes with those frames as they are now, or null when it shows them so already. */
    const drawn = (tab: Workflow): WorkflowNode[] | null => {
      const own = new Set(tab.nodes.map(node => node.id));
      const added = [...frames.values()].filter(frame => !own.has(frame.id));
      let changed = added.length > 0;
      const nodes = tab.nodes.map(node => {
        const frame = frames.get(node.id);
        if (frame) {
          if (node.type !== 'group' || look(node) === look(frame)) return node;
          changed = true;
          return frame;
        }
        // Which of those frames a node lies on follows the room too; a frame
        // among the room's nodes keeps the nodes the room says it has.
        if (node.parentId && !frames.has(node.parentId)) return node;
        const parentId = parentOf.get(node.id);
        const on = parentId && frames.has(parentId) ? parentId : undefined;
        if (on === node.parentId) return node;
        changed = true;
        return on ? { ...node, parentId: on } : withoutParent(node);
      });
      // Frames first: a parent comes before its children.
      return changed ? [...added, ...nodes] : null;
    };
    const shown = this.host.getWorkflow();
    if (!shown || !drawn(shown)) return;
    this.host.applyRemote(tab => {
      const nodes = drawn(tab);
      return nodes ? { nodes } : {};
    });
  }
}
