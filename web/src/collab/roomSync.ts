import type * as Y from 'yjs';
import type { WorkflowRow } from '@bionodulo/contract';
import { rowToWorkflow } from '../api/website';
import { withoutParent } from '../components/canvas/model/groups';
import type { WorkflowDocuments } from '../features/workflow/documents';
import { workflowSaveKey } from '../features/workflow/openWorkflow';
import { stableJson } from '../utils/stableJson';
import { logError } from '../state/logging';
import type { Workflow, WorkflowNode } from '../types';
import { createRemoteFillFit } from '../utils/cameraPolicy';
import { WorkflowYjsBridge } from './bridge';
import {
  decideFirstSync, mergeRoomContent, type FirstSyncFacts, type RoomAnswer, type RoomQuestion, type RoomRole,
} from './firstSync';
import {
  docContentId, docToWorkflow, isRoomEmpty, markRoomUnsaved, moveLegacyGroupsIntoNodes, readRoomStamp, roomContentId,
  roomWorkflowName, workflowToDoc, writeRoomStamp, type RoomContent,
} from './yjsDoc';

/** How long an empty room is left to whoever else is in it before the tab goes on without content from them. */
export const EMPTY_ROOM_WAIT_MS = 3000;
/**
 * How long after content was put into an empty room it is looked at. Whoever
 * fills a room sends more than one message: the workflow, and then the stamp
 * that says which saved revision it is.
 */
export const FILL_SETTLE_MS = 250;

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
   * The revision of the saved workflow the invitation handed over, where it
   * said (a cloud guest). It is what the age of that tab is judged by, and
   * what the guest writes into a room they fill.
   */
  handedRevision?: () => string | undefined;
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
  /** The same of a tab that left the room when that had not confirmed everything: the room may hold less. */
  leftUnconfirmed: () => string | undefined;
  /** Whether the room is known to hold everything this person wrote into its document. */
  delivered: () => boolean;
  /**
   * The tab is bound to the room, or leaves it, holding this content
   * (roomContentId). Not `confirmed`: the room may never have got some of it.
   */
  noteMatched: (content: string, confirmed: boolean) => void;
  /**
   * The tab is about to take an empty room that nobody ever filled: what it
   * holds becomes an undo step, so one Undo brings it back. Not called for
   * any other room: what a tab takes from a room that holds something, or
   * that was emptied and saved so, is the room's change, never a step of this
   * person's.
   */
  beforeReplace: () => void;
  /** `moot`: aborted when there is nothing left to ask; the question is then closed and answered with null. */
  ask: (question: RoomQuestion, moot?: AbortSignal) => Promise<RoomAnswer>;
  /**
   * A question waits for an answer (true): from the moment it is asked, and
   * on after it was closed without one. Or none waits any more (false). While
   * one waits the tab goes on beside the room, not in it. Told on every
   * change, and never left at true by a room that was bound or left.
   */
  onUnanswered?: (waiting: boolean) => void;
  /** Opens this content as a workflow of its own, in a tab that does not come on screen. */
  keepCopy: (workflow: Workflow, of: 'mine' | 'session') => void;
  /** The tab and the room hold the same from here on. */
  onBound?: () => void;
  /**
   * The room's content has arrived again in a tab that is bound: after a
   * reconnect, or when its tab is back on screen.
   */
  onRoomSeen?: () => void;
  /**
   * Somebody else changed the inside of this subgraph node at the same moment,
   * and the room kept their version: the last change made here inside it is
   * gone. The room's content is not touched by this - the later write stands -
   * the person is only told.
   */
  onSubgraphReplaced?: (nodeId: string) => void;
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
 *
 * A decision can take a while: the people in the room are asked for, an empty
 * room is left to them for a moment, the person thinks about a question. The
 * connection may close meanwhile, or another tab come on screen. Then neither
 * what the room holds nor who is in it is known any more, so nothing is
 * decided and no answer is acted on until its content has arrived again: what
 * is written into the document while the room is away would meet whatever the
 * others did as a concurrent write.
 */
export class RoomSync {
  bridge: WorkflowYjsBridge | null = null;
  /**
   * waiting   for the room's content
   * deciding  the people in the room are asked for
   * holding   the room is empty and left to whoever else is in it
   * asking    a question is open, or was put off
   */
  private state: 'waiting' | 'deciding' | 'holding' | 'asking' | 'bound' | 'stopped' = 'waiting';
  private questionOpen = false;
  /** What onUnanswered was told last. */
  private unanswered = false;
  /** The room's content has arrived over the connection that is open now. */
  private here = false;
  /** How often the room went away: tells whether it did while something was on its way. */
  private absences = 0;
  /** Whoever is in the empty room has had their time to fill it. */
  private waited = false;
  /**
   * The room was empty when this tab met it. Content that is there later was
   * put in by somebody in this session: it is not what an old session left
   * behind, also when they have gone by the time it is looked at.
   */
  private foundEmpty = false;
  /**
   * The tab was bound to an empty room that this person cannot write. What it
   * shows came from the invitation, not from their own editing, and nothing
   * would take away what the room does not hold: everything later arrives as a
   * patch of single entries. So the first content the room gets replaces it.
   */
  private boundToEmptyRoom = false;
  /** Takes the listener for that content off again. */
  private endEmptyRoomWatch: (() => void) | null = null;
  private endHold: (() => void) | null = null;
  /** Closes the question that is open. */
  private question: AbortController | null = null;
  /** While a question about a room that somebody is filling is open: looks whether what has come since settles it. */
  private lookAgain: (() => void) | null = null;
  // The tab as it was when the room was opened: what it held before any edit
  // made while waiting for the room.
  private startTab: Workflow | null = null;
  /**
   * The tab started from what an invitation handed over at this opening of the
   * room. Only then is a guest's start content something the room is known to
   * have held, and only then does the website's revision describe it; a guest
   * who comes back after a pause is judged like everyone else on that side, by
   * what the tab and the room last held together.
   */
  private fromInvite = false;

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
    const handed = this.host.openedWith?.() ?? null;
    this.fromInvite = handed !== null;
    this.startTab = handed ?? this.host.getWorkflow();
    if (synced) this.markSynced();
  }

  /** The room's content has arrived, on the first connection or on a later one. */
  markSynced(): void {
    this.here = true;
    if (this.state === 'waiting') this.decide();
    else if (this.state === 'bound') {
      this.host.onRoomSeen?.();
      // A viewer who was away while the room was filled.
      this.takeFilledRoom();
    } else this.lookAgain?.();
  }

  /**
   * The connection closed, or another tab came on screen: until the room's
   * content has arrived again nothing is decided. A question that is open or
   * was put off is not asked again for that.
   */
  markAway(): void {
    this.here = false;
    this.absences += 1;
    if (this.state === 'asking') return;
    this.waited = false;
    if (this.state !== 'holding') return;
    this.endHold?.();
    this.state = 'waiting';
  }

  /**
   * The person asks for a question they put off, or the tab is back on screen:
   * it is asked again, once the room can be seen. A bound tab that was changed
   * while it was away (renamed from the tab strip, a newer revision loaded into
   * it) holds something its document does not: the document takes it like any
   * edit made offline, so the two are the same again before the room is met.
   */
  resume(): void {
    if (this.state === 'asking' && !this.questionOpen) {
      if (!this.here) this.waited = false;
      this.decideOnceHere();
    }
    if (this.state !== 'bound' || !this.host.canWrite()) return;
    const tab = this.host.getWorkflow();
    if (!tab || roomContentId(tab) === docContentId(this.doc, tab)) return;
    workflowToDoc(tab, this.doc);
  }

  /**
   * Notes what the tab and the room hold now, for the next time they meet:
   * once the two are bound, when the document is dropped, and when the page
   * goes away. While the document holds edits the room has not confirmed they
   * do not agree on it: on a line that died unnoticed those edits are in this
   * document only. That is noted with it, and the room itself settles it the
   * next time: one that holds exactly that content had got them after all.
   */
  remember(): void {
    if (this.state !== 'bound') return;
    this.host.noteMatched(
      docContentId(this.doc, this.host.getWorkflow() ?? { name: '', parameters: [] }), this.host.delivered(),
    );
  }

  /** Takes the open question off the screen: this document is about to be dropped, so no answer to it counts. */
  closeQuestion(): void {
    this.question?.abort();
  }

  stop(): void {
    if (this.state === 'stopped') return;
    this.setUnanswered(false);
    this.endEmptyRoomWatch?.();
    this.endHold?.();
    this.remember();
    this.state = 'stopped';
    this.bridge?.unbind();
    this.bridge = null;
  }

  /** Says whether a question waits for an answer, when that has changed. */
  private setUnanswered(waiting: boolean): void {
    if (this.unanswered === waiting) return;
    this.unanswered = waiting;
    this.host.onUnanswered?.(waiting);
  }

  /** Decides now, or when the room's content has arrived again if it is away. */
  private decideOnceHere(): void {
    if (this.here) this.decide();
    else this.state = 'waiting';
  }

  private decide(): void {
    this.state = 'deciding';
    this.withOthers(others => this.settle(others), () => this.decideOnceHere());
  }

  /**
   * Tells `counted` how many others are in the room, null when that cannot be
   * told. Where the room itself says who is in it, that is known and handed
   * over at once; the app's backend has to be asked. A count that comes after
   * the room went away, also if it is back by then, is about the people of
   * before: it is dropped, and `outdated` is called instead.
   */
  private withOthers(counted: (others: number | null) => void, outdated: () => void): void {
    let others: ReturnType<RoomHost['countOthers']> = null;
    try {
      others = this.host.countOthers();
    } catch { /* not known */ }
    if (!(others instanceof Promise)) {
      counted(others);
      return;
    }
    const asked = this.absences;
    void others.catch(() => null).then(count => {
      if (this.stopped) return;
      if (this.absences === asked) counted(count);
      else outdated();
    });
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
    if (facts.roomEmpty) this.foundEmpty = true;
    switch (decideFirstSync(facts)) {
      case 'wait':
        return this.holdForContent();
      case 'bind':
        if (facts.roomEmpty && !facts.canWrite) this.watchEmptyRoom();
        return this.bind();
      case 'push':
        return this.push(tab);
      case 'adopt':
        return this.adopt(tab);
      case 'adoptKeepMine':
        this.host.keepCopy(tab, 'mine');
        return this.adopt(tab);
      case 'merge':
        return this.merge(tab);
      case 'askSaved':
        return this.answer('saved', await this.ask({ kind: 'saved', workflowName: tab.name }));
      case 'askSession':
        if (this.foundEmpty) return this.askWhileFilling(tab);
        return this.answer('session', await this.ask({ kind: 'session', workflowName: tab.name }));
    }
  }

  /**
   * Watches an empty room this person cannot write for its first content. The
   * connection's own sync flag does not turn true again while a connected
   * viewer watches a member fill the room, so the document itself is listened
   * to, with the same settle as the hold above: a room that arrives entry by
   * entry is taken once and not per entry.
   */
  private watchEmptyRoom(): void {
    this.boundToEmptyRoom = true;
    if (this.endEmptyRoomWatch) return;
    let settling: ReturnType<typeof setTimeout> | undefined;
    const look = () => {
      settling = undefined;
      this.takeFilledRoom();
    };
    const onUpdate = () => { settling ??= setTimeout(look, FILL_SETTLE_MS); };
    this.doc.on('update', onUpdate);
    this.endEmptyRoomWatch = () => {
      clearTimeout(settling);
      this.doc.off('update', onUpdate);
      this.endEmptyRoomWatch = null;
    };
  }

  /**
   * Shows what the room holds, once, in a tab that was bound to it while it was
   * empty. The bridge that bind() made stays: adopt() would bind a second one
   * over the same document. The person is asked nothing - what the tab showed
   * came from the invitation, not from their own editing.
   */
  private takeFilledRoom(): void {
    if (!this.boundToEmptyRoom || this.state !== 'bound' || isRoomEmpty(this.doc)) return;
    const tab = this.host.getWorkflow();
    if (!tab) return;
    this.boundToEmptyRoom = false;
    this.endEmptyRoomWatch?.();
    this.replaceTab(tab, this.roomContent(tab));
  }

  /** Leaves the empty room to whoever else is in it, for a moment, and decides anew. */
  private holdForContent(): void {
    this.state = 'holding';
    const end = Date.now() + EMPTY_ROOM_WAIT_MS;
    let filled = false;
    const look = () => {
      const left = end - Date.now();
      // Put in and taken out again: the rest of the time is still theirs.
      if (isRoomEmpty(this.doc) && left > 0) {
        filled = false;
        timer = setTimeout(look, left);
        return;
      }
      this.endHold?.();
      this.waited = true;
      this.decide();
    };
    const onUpdate = () => {
      if (filled || isRoomEmpty(this.doc)) return;
      filled = true;
      clearTimeout(timer);
      timer = setTimeout(look, FILL_SETTLE_MS);
    };
    let timer = setTimeout(look, EMPTY_ROOM_WAIT_MS);
    this.doc.on('update', onUpdate);
    this.endHold = () => {
      clearTimeout(timer);
      this.doc.off('update', onUpdate);
      this.endHold = null;
    };
  }

  /**
   * Asks about a room that was empty when this tab met it, and may be so still:
   * what whoever is in it puts in can come while the question is open, and the
   * stamp that says what it is later than the content. When what would be done
   * with the room by now needs no question, that is done and the question goes
   * away.
   */
  private async askWhileFilling(tab: Workflow): Promise<void> {
    const moot = new AbortController();
    let settling: ReturnType<typeof setTimeout> | undefined;
    const look = () => {
      settling = undefined;
      // While the room is away nothing can be said; markSynced looks again.
      if (this.stopped || !this.here || isRoomEmpty(this.doc)) return;
      this.withOthers(others => {
        const now = this.host.getWorkflow();
        if (now && decideFirstSync(this.facts(now, others)) !== 'askSession') moot.abort();
      }, () => undefined);
    };
    const lookSoon = () => {
      settling ??= setTimeout(look, FILL_SETTLE_MS);
    };
    this.lookAgain = lookSoon;
    this.doc.on('update', lookSoon);
    const answer = await this.ask({ kind: 'session', workflowName: tab.name }, moot);
    this.lookAgain = null;
    clearTimeout(settling);
    this.doc.off('update', lookSoon);
    // An answer that was given before the content settled the question stands.
    if (answer || !moot.signal.aborted) this.answer('session', answer);
    else if (!this.stopped) this.decideOnceHere();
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
    // over, or what the tab held when it last matched this room). What the tab
    // left with unconfirmed counts once the room is seen to hold exactly that.
    //
    // A cloud guest's start content counts only at the opening that followed
    // the join answer: that answer handed the content over and said which
    // saved revision it is. A guest who comes back later brings a tab of
    // unknown age, like anybody else. The role stays in the condition:
    // openedWith answers for a local guest too, whose first sync does not
    // change (D-01 is open).
    const guestOfInvite = this.host.role() === 'cloudGuest' && this.fromInvite;
    const revision = guestOfInvite ? this.host.handedRevision?.() : undefined;
    const start = this.startTab;
    if (!start) return { content: null, changed: true, revision };
    const startContent = roomContentId(start);
    const shared = isBlank(start) || guestOfInvite || this.host.matched() === startContent
      || (this.host.leftUnconfirmed() === startContent && docContentId(this.doc, start) === startContent);
    return shared ? { content: start, changed: startContent !== tabContent, revision } : { content: null, changed: true, revision };
  }

  private facts(tab: Workflow, others: number | null): FirstSyncFacts {
    const tabContent = roomContentId(tab);
    const base = this.base(tabContent);
    const roomEmpty = isRoomEmpty(this.doc);
    const counted = others ?? 1;
    const roomContent = docContentId(this.doc, tab);
    const lastHeld = this.host.matched() ?? this.host.leftUnconfirmed();
    return {
      role: this.host.role(),
      canWrite: this.host.canWrite(),
      // Whoever filled the room since this tab met it counts, also when they have left.
      others: this.foundEmpty && !roomEmpty ? Math.max(counted, 1) : counted,
      roomEmpty,
      waited: this.waited,
      roomContent,
      roomChanged: lastHeld !== undefined && lastHeld !== roomContent,
      tabContent,
      tabBlank: isBlank(tab),
      tabChanged: base.changed,
      hasBase: base.content !== null,
      stamp: readRoomStamp(this.doc),
      tabRevision: base.revision,
    };
  }

  private async ask(question: RoomQuestion, moot = new AbortController()): Promise<RoomAnswer> {
    this.state = 'asking';
    this.questionOpen = true;
    this.question = moot;
    // Said when the question opens, not when it is closed: from here on the
    // tab waits for an answer, and the badge and the tab strip show it.
    this.setUnanswered(true);
    try {
      const answer = await this.host.ask(question, moot.signal);
      // Not once this room was left: stop() said that nothing waits, and by
      // now the tab may be in the room again with a document of its own.
      if (!this.stopped) this.setUnanswered(!answer && !moot.signal.aborted);
      return answer;
    } finally {
      this.questionOpen = false;
      this.question = null;
    }
  }

  /**
   * Acts on the answer to a question of this kind, with the tab and the room
   * as they are by now. An answer that is given while the room is away is not
   * acted on: once its content has arrived again the two are compared anew,
   * and the person is asked again if there is still something to ask.
   */
  private answer(asked: 'saved' | 'session', answer: RoomAnswer): void {
    if (this.stopped || !answer) return;
    if (!this.here) {
      this.state = 'waiting';
      return;
    }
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
    if (this.host.role() === 'cloudGuest') this.stampGuestPush();
    this.bind();
  }

  /**
   * What a guest's own content says about the save the room now holds. A guest
   * has no row, so nothing else would ever stamp this room, and no stamp at all
   * means something else: a room without one that nobody is in counts as
   * abandoned, and the next team member's saved row would replace the guest's
   * work without a question.
   *
   * With the invitation's revision the stamp is true as written: the website
   * said that this content is that revision, so the room is that revision plus
   * whatever the guest edited since. Otherwise (a guest who came back and kept
   * theirs, a website that names no revision) nobody can name a saved revision
   * this room holds, and whoever joins is asked.
   *
   * Called while startTab is still set, before bind() clears it.
   */
  private stampGuestPush(): void {
    const revision = this.fromInvite ? this.host.handedRevision?.() : undefined;
    if (revision && this.startTab) writeRoomStamp(this.doc, { revision, content: roomContentId(this.startTab) });
    else markRoomUnsaved(this.doc);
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
      if (!this.here) {
        this.state = 'waiting';
        return;
      }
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
    // What the tab takes from a room that holds something reaches it as a
    // change of the room (applyRemote), which the undo history follows without
    // a step: a step back to what the tab held would be written into the room
    // like any edit, and would take the session's work from everybody and
    // from the saved row. The person's own earlier steps stay theirs. Only an
    // empty room that nobody ever filled is taken as a step, so that one Undo
    // brings the person's workflow back into a room nobody else wrote; a room
    // with a stamp was emptied by the people in it and saved so. Nothing of
    // the person's is replaced in an empty tab.
    if (!isBlank(tab) && isRoomEmpty(this.doc) && readRoomStamp(this.doc) === null) this.host.beforeReplace();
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
      onSubgraphReplaced: nodeId => host.onSubgraphReplaced?.(nodeId),
      getNodes: () => tabOf()?.nodes ?? [],
      getEdges: () => tabOf()?.edges ?? [],
      getComments: () => tabOf()?.comments ?? [],
      getParameters: () => tabOf()?.parameters,
    });
    bridge.bind();
    this.bridge = bridge;
    this.state = 'bound';
    this.startTab = null;
    // A question that was put off can be settled without being asked again.
    this.setUnanswered(false);
    const tab = tabOf();
    if (tab && completeRoom && host.canWrite()) {
      // A room that never held a name or parameters gets the tab's. Only then:
      // the tab as last rendered may not show yet what it has just taken.
      if (!roomWorkflowName(doc)) bridge.onNameChanged(tab.name);
      if (!doc.getMap('meta').has('parameters')) bridge.onParametersChanged(tab.parameters);
    }
    this.takeLegacyGroups();
    // Now, not only when the tab leaves: a page that is killed says nothing any more.
    this.remember();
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
