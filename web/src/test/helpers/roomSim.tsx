// Several people in one cloud room, each of them the editor's own modules
// (tabs, undo, save queue, the collaboration unit, y-websocket) loaded apart
// from the others'. Stood in for: the website (rows with its 409 rule, room
// tokens, joining by link), the socket (delay, offline, a line that dies
// without a word) and the room. Fake timers and a seed make a run repeatable.
import { act, render } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import * as decoding from 'lib0/decoding';
import * as encoding from 'lib0/encoding';
import { setTimeout as realTimeout } from 'node:timers';
import { vi } from 'vitest';
import { Awareness, applyAwarenessUpdate, encodeAwarenessUpdate, removeAwarenessStates } from 'y-protocols/awareness';
import * as syncProtocol from 'y-protocols/sync';
import * as Y from 'yjs';
import type { CommandContext } from '../../commands/context';
import type { VersionStore } from '../../features/versions/versionStores';
import type { Workflow, WorkflowNode } from '../../types';
import type { Editor } from './editorWithRoom';

const realImmediate = setImmediate;
export const tickReal = () => new Promise<void>(resolve => realImmediate(resolve));
/**
 * Gives the parts the editor loads on first use the real time they need, while
 * the clock of the test stands still: how long a module takes to load must not
 * decide what happens when.
 */
const loaded = () => new Promise<void>(resolve => realTimeout(resolve, 25));

export function rng(seed: number) {
  let a = seed >>> 0;
  const next = () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  return { next, int: (n: number) => Math.floor(next() * n), pick: <T,>(list: readonly T[]): T => list[Math.floor(next() * list.length)] };
}
export type Rng = ReturnType<typeof rng>;

/** As PostgreSQL's jsonb hands a document back: keys by length, then by bytes. */
function jsonb(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(jsonb);
  if (value && typeof value === 'object') {
    return Object.fromEntries(Object.entries(value).sort(([a], [b]) => a.length - b.length || (a < b ? -1 : 1)).map(([k, v]) => [k, jsonb(v)]));
  }
  return value;
}

interface Row { id: string; name: string; description: string | null; definition: Record<string, unknown>; updatedAt: string; requestId?: string }

/** The room protocols the stand-in website mints for, as the real one has them. */
const PROTOCOLS = [1, 2];

/** The room name the website answers for a workflow and a protocol. */
export function roomOfProtocol(workflowId: string, protocol = 1): string {
  return protocol === 1 ? `team_${workflowId}` : `team_${workflowId}_p${protocol}`;
}

/** The room the editor of this build is put into: it names ROOM_PROTOCOL in every request. */
export const ROOM = roomOfProtocol('wf', 2);

export class Sim {
  rows = new Map<string, Row>();
  /** What the website kept of each row before a restore or under a name, newest first. */
  versions = new Map<string, Array<{ id: string; name: string | null; definition: Row['definition'] }>>();
  rooms = new Map<string, Room>();
  clients: Client[] = [];
  log: string[] = [];
  tokenLife = 15 * 60;
  worker: 'new' | 'old' = 'new';
  /**
   * What a join answer names as the revision of the content it hands over: the
   * row's own, another one a case sets, or nothing at all (null, a website
   * from before it said).
   */
  joinRevision: string | null | undefined = undefined;
  saves = 0;
  /** Told of every save the website stored, with who sent it. */
  onSaved: ((who: Client | undefined, body: Record<string, unknown>) => void) | null = null;
  private lastRevision = 0;
  constructor(readonly random: Rng, public delay: [number, number] = [5, 60]) {}

  say(text: string) { this.log.push(`${((Date.now() - T0) / 1000).toFixed(2)} ${text}`); }

  revision(): string {
    this.lastRevision = Math.max(Date.now(), this.lastRevision + 1);
    return new Date(this.lastRevision).toISOString();
  }

  room(name: string): Room {
    let room = this.rooms.get(name);
    if (!room) this.rooms.set(name, room = new Room(name, this));
    return room;
  }

  lag() { return this.delay[0] + this.random.int(this.delay[1] - this.delay[0] + 1); }

  fetch = async (input: string | URL | Request, init: RequestInit = {}): Promise<Response> => {
    const path = String(input).replace(/^\/api/, '');
    const headers = init.headers as Record<string, string> ?? {};
    const who = this.clients.find(c => c.key === headers['x-client']);
    await new Promise(resolve => setTimeout(resolve, this.lag()));
    if (who && !who.online) throw new TypeError('Failed to fetch');
    const answer = this.route(path, init.method ?? 'GET', init.body ? JSON.parse(String(init.body)) : null, who);
    await new Promise(resolve => setTimeout(resolve, this.lag()));
    if (who && !who.online) throw new TypeError('Failed to fetch');
    return new Response(JSON.stringify(answer.body), { status: answer.status, headers: { 'Content-Type': 'application/json' } });
  };

  private route(path: string, method: string, body: Record<string, unknown> | null, who?: Client): { status: number; body: unknown } {
    const ok = (data: unknown) => ({ status: 200, body: { success: true, data } });
    const no = (status: number, error: string) => ({ status, body: { success: false, error } });
    const guest = who?.kind === 'guest' || who?.kind === 'viewer';
    // The room is named by the protocol the caller asks for, and a protocol
    // this website does not mint for is refused.
    const protocol = body?.protocol === undefined || body?.protocol === null ? 1 : body.protocol;
    const token = (extra = {}) => {
      const role = who?.kind === 'viewer' ? 'viewer' : 'editor';
      const exp = Math.floor(Date.now() / 1000) + this.tokenLife;
      return {
        room: roomOfProtocol(String(body?.workflowId ?? 'wf'), protocol as number),
        token: `${exp}.${role}.${who?.key}`, host: 'rooms.test', expiresAt: exp, ...extra,
      };
    };
    const badProtocol = !PROTOCOLS.includes(protocol as number);
    if (path === '/collab/token') {
      if (badProtocol) return no(400, `protocol must be one of ${PROTOCOLS.join(', ')}`);
      if (who?.removed) return no(guest ? 404 : 403, 'removed');
      if (!this.rows.has(String(body?.workflowId))) return no(400, 'workflowId must be a workflow UUID');
      return ok(token(guest ? { renewalToken: 'bns_x', runToken: 'bns_x' } : {}));
    }
    if (path === '/collab/join') {
      if (badProtocol) return no(400, `protocol must be one of ${PROTOCOLS.join(', ')}`);
      const row = this.rows.get('wf')!;
      return ok({
        member: false, role: who?.kind === 'viewer' ? 'viewer' : 'editor', identity: { name: who!.key, kind: 'guest' },
        workflow: {
          id: row.id, name: row.name, definition: jsonb(row.definition),
          ...(this.joinRevision === null ? {} : { updatedAt: this.joinRevision ?? row.updatedAt }),
        },
        ...token({ renewalToken: 'bns_x', runToken: 'bns_x' }),
      });
    }
    if (guest && !who?.account) return no(401, 'signed out');
    // A guest with an account of another team: none of this team's rows exist for them.
    if (guest && (path === '/collab/invites' || path === '/workflows/wf')) return no(404, 'Workflow not found');
    if (guest && path === '/workflows' && method === 'GET') return ok([]);
    if (path === '/collab/invites') return ok({ link: 'https://x/build?workflow=wf&invite=bni_x', token: 'bni_x' });
    if (path === '/workflows' && method === 'GET') {
      return ok([...this.rows.values()].sort((a, b) => (a.updatedAt < b.updatedAt ? 1 : -1)).map(({ definition: _d, ...row }) => row));
    }
    if (path === '/workflows' && method === 'POST') {
      const requestId = String(body!.clientRequestId ?? '');
      const known = [...this.rows.values()].find(row => requestId && row.requestId === requestId);
      if (known) return ok({ ...known, definition: jsonb(known.definition) });
      const id = `row-${this.rows.size + 1}`;
      const row: Row = { id, name: String(body!.name).trim(), description: null, definition: body!.definition as Row['definition'] ?? { nodes: [], edges: [] }, updatedAt: this.revision(), requestId };
      this.rows.set(id, row);
      this.say(`site: ${who?.key} created ${id} "${row.name}" ${JSON.stringify(((row.definition.nodes ?? []) as WorkflowNode[]).map(n => n.id))}`);
      return ok({ ...row, definition: jsonb(row.definition) });
    }
    const one = /^\/workflows\/([^/]+)$/.exec(path);
    if (one) {
      const row = this.rows.get(one[1]);
      if (!row) return no(404, 'Workflow not found');
      if (method === 'GET') return ok({ ...row, definition: jsonb(row.definition) });
      if (method === 'PUT') {
        if (body!.expectedUpdatedAt !== undefined && body!.expectedUpdatedAt !== row.updatedAt) {
          this.say(`site: ${who?.key} PUT refused 409 (named ${String(body!.expectedUpdatedAt).slice(11)}, row ${row.updatedAt.slice(11)})`);
          return no(409, 'changed');
        }
        const next = { name: String(body!.name).trim(), description: (body!.description as string | null) || null, definition: body!.definition as Row['definition'] };
        const same = JSON.stringify([next.name, next.description, jsonb(next.definition)]) === JSON.stringify([row.name, row.description, jsonb(row.definition)]);
        Object.assign(row, next, same ? {} : { updatedAt: this.revision() });
        this.saves += 1;
        if (!same) this.onSaved?.(who, body!);
        this.say(`site: ${who?.key} PUT ${row.id} -> ${row.updatedAt.slice(11)} ${JSON.stringify(((row.definition.nodes ?? []) as WorkflowNode[]).map(n => `${n.id}=${String(n.params.v)}`))}`);
        return ok({ id: row.id, name: row.name, description: row.description, updatedAt: row.updatedAt, version: 1 });
      }
    }
    const versions = /^\/workflows\/([^/]+)\/versions(?:\/([^/]+)\/restore)?$/.exec(path);
    const row = versions && this.rows.get(versions[1]);
    if (row && method === 'POST') {
      if (body!.expectedUpdatedAt !== undefined && body!.expectedUpdatedAt !== row.updatedAt) {
        this.say(`site: ${who?.key} version refused 409`);
        return no(409, 'changed');
      }
      const kept = this.versions.get(row.id) ?? [];
      const restored = kept.find(version => version.id === versions[2]);
      if (versions[2] && !restored) return no(404, 'Version not found');
      const version = { id: `v${kept.length + 1}`, name: (body!.name as string | undefined) ?? null, definition: row.definition };
      this.versions.set(row.id, [version, ...kept]);
      if (!restored) return ok({ ...version, automatic: false });
      Object.assign(row, { definition: { ...restored.definition, comments: row.definition.comments }, updatedAt: this.revision() });
      this.say(`site: ${who?.key} restored ${restored.id} -> ${row.updatedAt.slice(11)}`);
      return ok({ ...row, definition: jsonb(row.definition) });
    }
    return no(404, `no route ${method} ${path}`);
  }

  async step(ms: number, slice = 20): Promise<void> {
    for (let left = ms; left > 0; left -= slice) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(Math.min(slice, left));
        await tickReal();
      });
    }
  }

  async until(what: string, test: () => boolean, max = 20_000): Promise<void> {
    for (let spent = 0; !test(); spent += 20) {
      if (spent > max) throw new Error(`never: ${what}\n${this.log.slice(-40).join('\n')}`);
      await this.step(20);
    }
  }
}

export let T0 = 0;
export const startClock = () => { T0 = Date.now(); };

/** The room worker as infrastructure/cloudflare/src/room.ts has it (`old`: the baseline's). */
export class Room {
  storage: Uint8Array[] = [];
  doc!: Y.Doc;
  awareness!: Awareness;
  sessions = new Map<SimSocket, true>();
  speakers = new Map<number, SimSocket>();
  constructor(readonly name: string, private sim: Sim) { this.build(); }

  build() {
    this.awareness?.destroy();
    this.doc = new Y.Doc();
    this.awareness = new Awareness(this.doc);
    this.awareness.setLocalState(null);
    this.speakers = new Map();
    for (const update of this.storage) Y.applyUpdate(this.doc, update);
    const { doc, awareness } = this;
    doc.on('update', (update: Uint8Array) => {
      this.storage.push(update);
      const encoder = encoding.createEncoder();
      encoding.writeVarUint(encoder, 0);
      syncProtocol.writeUpdate(encoder, update);
      this.all(encoding.toUint8Array(encoder));
    });
    awareness.on('update', ({ added, updated, removed }: { added: number[]; updated: number[]; removed: number[] }, origin: unknown) => {
      for (const client of removed) this.speakers.delete(client);
      if (origin instanceof SimSocket) for (const client of [...added, ...updated]) this.speakers.set(client, origin);
      this.all(this.presence([...added, ...updated, ...removed]));
    });
  }

  private presence(clients: number[]) {
    const encoder = encoding.createEncoder();
    encoding.writeVarUint(encoder, 1);
    encoding.writeVarUint8Array(encoder, encodeAwarenessUpdate(this.awareness, clients));
    return encoding.toUint8Array(encoder);
  }

  private all(message: Uint8Array) { for (const ws of this.sessions.keys()) ws.fromServer(message); }

  register(ws: SimSocket) {
    const encoder = encoding.createEncoder();
    encoding.writeVarUint(encoder, 0);
    syncProtocol.writeSyncStep1(encoder, this.doc);
    ws.fromServer(encoding.toUint8Array(encoder));
    if (this.awareness.getStates().size > 0) ws.fromServer(this.presence([...this.awareness.getStates().keys()]));
    this.sessions.set(ws, true);
  }

  expire() {
    if (this.sim.worker === 'old') return;
    const gone = [...this.sessions.keys()].filter(ws => ws.exp * 1000 <= Date.now());
    for (const ws of gone) ws.serverClose(4001);
    if (gone.length) this.remove(gone);
  }

  message(ws: SimSocket, data: Uint8Array) {
    this.expire();
    if (!this.sessions.has(ws)) return;
    const decoder = decoding.createDecoder(data);
    const type = decoding.readVarUint(decoder);
    if (type === 1) {
      applyAwarenessUpdate(this.awareness, decoding.readVarUint8Array(decoder), ws);
      return;
    }
    const kind = decoding.peekVarUint(decoder);
    if (kind !== 0 && ws.role !== 'editor') return;
    const answer = encoding.createEncoder();
    encoding.writeVarUint(answer, 0);
    syncProtocol.readSyncMessage(decoder, answer, this.doc, null);
    if (encoding.length(answer) <= 1) return;
    if (this.sim.worker === 'old') this.all(encoding.toUint8Array(answer));
    else ws.fromServer(encoding.toUint8Array(answer));
  }

  remove(gone: SimSocket[]) {
    for (const ws of gone) this.sessions.delete(ws);
    const clients = this.sim.worker === 'old' ? [...this.awareness.getStates().keys()]
      : [...this.speakers].filter(([, ws]) => gone.includes(ws)).map(([client]) => client);
    removeAwarenessStates(this.awareness, clients, null);
  }

  /** The object is built anew from its storage: with the sockets it had (hibernation), or all closed (a deploy). */
  restart(keepSockets: boolean) {
    const sockets = [...this.sessions.keys()];
    this.sessions = new Map();
    this.build();
    for (const ws of sockets) {
      if (keepSockets) this.register(ws);
      else ws.serverClose(1006);
    }
  }
}

let currentSim: Sim;
export const installSim = (sim: Sim) => { currentSim = sim; vi.stubGlobal('fetch', sim.fetch); vi.stubGlobal('WebSocket', SimSocket); };

export class SimSocket {
  static CONNECTING = 0; static OPEN = 1; static CLOSING = 2; static CLOSED = 3;
  OPEN = 1;
  readyState = 0;
  binaryType = '';
  onopen: ((e: unknown) => void) | null = null;
  onmessage: ((e: { data: ArrayBuffer }) => void) | null = null;
  onclose: ((e: unknown) => void) | null = null;
  onerror: ((e: unknown) => void) | null = null;
  private listeners: Array<(e: unknown) => void> = [];
  readonly role: string;
  readonly exp: number;
  readonly client: Client;
  private room: Room;
  private upAt = 0;
  private downAt = 0;
  private sim = currentSim;
  constructor(readonly url: string) {
    const parsed = new URL(url);
    const [exp, role, key] = (parsed.searchParams.get('token') ?? '').split('.');
    this.exp = Number(exp);
    this.role = role;
    this.client = this.sim.clients.find(c => c.key === key)!;
    this.room = this.sim.room(parsed.pathname.split('/').pop()!);
    this.client.sockets.add(this);
    setTimeout(() => {
      if (this.readyState !== 0) return;
      if (!this.client.online || this.exp * 1000 <= Date.now()) {
        this.onerror?.({});
        this.closed(1006);
        return;
      }
      this.readyState = 1;
      this.room.register(this);
      this.onopen?.({});
    }, 2 * this.sim.lag());
  }

  addEventListener(type: string, listener: (e: unknown) => void) { if (type === 'message') this.listeners.push(listener); }
  removeEventListener() { /* unused */ }

  send(data: Uint8Array) {
    if (this.readyState !== 1 || this.client.line === 'dead') return;
    const copy = new Uint8Array(data);
    this.upAt = Math.max(this.upAt, Date.now() + this.sim.lag());
    setTimeout(() => {
      // What was on its way when the client closed still arrives; a line that died brings nothing.
      if (this.client.line === 'dead' || !this.room.sessions.has(this)) return;
      this.room.message(this, copy);
    }, this.upAt - Date.now());
  }

  fromServer(message: Uint8Array) {
    const data = new ArrayBuffer(message.length);
    new Uint8Array(data).set(message);
    this.downAt = Math.max(this.downAt, Date.now() + this.sim.lag());
    setTimeout(() => {
      if (this.readyState !== 1 || this.client.line === 'dead') return;
      this.onmessage?.({ data });
      for (const listener of [...this.listeners]) listener({ data });
    }, this.downAt - Date.now());
  }

  /** The server or the network ends the connection. */
  serverClose(code: number) {
    this.downAt = Math.max(this.downAt, Date.now() + this.sim.lag());
    setTimeout(() => this.closed(code), this.downAt - Date.now());
  }

  private closed(code: number) {
    if (this.readyState === 3) return;
    this.readyState = 3;
    this.client.sockets.delete(this);
    this.onclose?.({ code, reason: '' });
  }

  close() {
    if (this.readyState >= 2) return;
    this.readyState = 2;
    this.upAt = Math.max(this.upAt, Date.now() + this.sim.lag());
    setTimeout(() => {
      if (this.room.sessions.has(this)) this.room.remove([this]);
      this.closed(1000);
    }, this.upAt - Date.now());
  }

  /** The page is gone or the network went: the server hears of it a little later. */
  cut() {
    setTimeout(() => { if (this.room.sessions.has(this)) this.room.remove([this]); }, this.sim.lag());
    this.closed(1006);
  }
}

type Modules = {
  editor: typeof import('./editorWithRoom');
  atoms: typeof import('../../state/appAtoms');
  session: typeof import('../../state/collabSession');
  dialogs: typeof import('../../state/dialogs');
  apply: typeof import('../../features/templates/applyInRoom');
  documents: typeof import('../../features/workflow/documents');
  notifications: typeof import('../../state/notifications');
  commands: typeof import('../../commands/context');
  versions: typeof import('../../features/versions/versionStores');
};

export type Kind = 'member' | 'guest' | 'viewer';

export class Client {
  sockets = new Set<SimSocket>();
  online = true;
  line: 'up' | 'dead' = 'up';
  removed = false;
  alive = false;
  api: { current: Editor | null } = { current: null };
  questions: string[] = [];
  m!: Modules;
  private view: { unmount: () => void } | null = null;
  /** A guest who is signed in to an account of another team. */
  account = false;
  constructor(readonly sim: Sim, readonly key: string, readonly kind: Kind, readonly user = key) { sim.clients.push(this); }

  get isGuest() { return this.kind !== 'member'; }

  async boot(): Promise<void> {
    vi.resetModules();
    if (this.isGuest) {
      window.history.replaceState({}, '', '/build?workflow=wf&invite=bni_x');
      localStorage.setItem('bionodulo.collab.guestName', this.key);
    } else {
      window.history.replaceState({}, '', '/build');
    }
    const session = await import('../../api/session');
    session.getCloudSession().authHeader = async () => ({ 'x-client': this.key });
    this.m = {
      editor: await import('./editorWithRoom'),
      atoms: await import('../../state/appAtoms'),
      session: await import('../../state/collabSession'),
      dialogs: await import('../../state/dialogs'),
      apply: await import('../../features/templates/applyInRoom'),
      documents: await import('../../features/workflow/documents'),
      notifications: await import('../../state/notifications'),
      commands: await import('../../commands/context'),
      versions: await import('../../features/versions/versionStores'),
    };
    await import('../../i18n');
    const store = getDefaultStore();
    store.set(this.m.atoms.cloudConfigAtom, {
      editorMode: true, accountUrl: null, clerkPublishableKey: null, oauth: null,
      user: this.isGuest && !this.account ? null : { id: this.user, name: this.user, email: '' },
      team: this.isGuest ? (this.account ? { id: 'other-team', name: 'Other' } : null) : { id: 'team', name: 'Team' },
    } as never);
    store.set(this.m.atoms.authUserAtom, this.isGuest && !this.account ? null : { id: this.user, name: this.user, color: '#123456' } as never);
    this.api = { current: null };
    const { EditorWithRoom } = this.m.editor;
    await act(async () => { this.view = render(<EditorWithRoom api={this.api} />); });
    await act(loaded);
    this.alive = true;
    this.sim.say(`${this.key} booted`);
  }

  get store() { return getDefaultStore(); }
  get status() { return this.store.get(this.m.session.collabSessionAtom).status; }
  get connection() { return this.store.get(this.m.session.collabConnectionAtom); }
  get waits() { return this.store.get(this.m.session.collabUnansweredAtom); }
  get tab(): Workflow | null { return this.api.current?.workflows.find(w => w.id === 'wf') ?? null; }
  get onScreen() { return this.api.current?.activeWorkflow.id === 'wf'; }
  get room() { return this.m.session.collabRoom.current; }
  get save() { return this.api.current?.cloudSaveStates['wf']; }

  share() { act(() => this.m.session.requestCollab({ type: 'create' })); this.sim.say(`${this.key} opens the session`); }
  /** After share(), or anything else that makes the editor load a part of itself. */
  settled() { return act(loaded); }
  leave() { act(() => this.m.session.requestCollab({ type: 'leave' })); this.sim.say(`${this.key} leaves the session`); }

  private hand(patch: Partial<Workflow>) {
    if (patch.nodes) this.room?.onNodesChanged(patch.nodes);
    if (patch.edges) this.room?.onEdgesChanged(patch.edges);
    if (patch.parameters) this.room?.onParametersChanged(patch.parameters);
    this.api.current!.editWorkflow(this.api.current!.activeIndex, patch);
  }

  edit(change: (tab: Workflow) => Partial<Workflow>, step = true) {
    act(() => {
      const patch = change(this.api.current!.activeWorkflow);
      if (this.api.current!.history.queuePatch(patch)) this.hand(patch);
    });
    if (step) act(() => this.api.current!.history.pushHistory());
  }

  set(id: string, v: string) {
    this.sim.say(`${this.key} sets ${id}=${v}`);
    this.edit(tab => ({ nodes: tab.nodes.map(n => (n.id === id ? { ...n, params: { ...n.params, v } } : n)) }));
  }
  add(id: string, v: string) {
    this.sim.say(`${this.key} adds ${id}=${v}`);
    this.edit(tab => ({ nodes: [...tab.nodes, { id, type: 'fastqc', position: [0, 0], params: { v } }] }));
  }
  del(id: string) {
    this.sim.say(`${this.key} deletes ${id}`);
    this.edit(tab => ({ nodes: tab.nodes.filter(n => n.id !== id) }));
  }

  /** The page is reloaded or closed: no React clean-up counts, timers and sockets are simply gone. */
  async kill(): Promise<void> {
    this.sim.say(`${this.key} page gone`);
    this.alive = false;
    for (const socket of [...this.sockets]) { socket.onclose = null; socket.cut(); }
    await act(async () => { this.view?.unmount(); });
    this.view = null;
  }

  goOffline() { this.sim.say(`${this.key} offline`); this.online = false; for (const socket of [...this.sockets]) socket.cut(); }
  goOnline() {
    this.sim.say(`${this.key} online`);
    // A line that died does not come back: what was open on it is found closed.
    if (this.line === 'dead') for (const socket of [...this.sockets]) socket.cut();
    this.online = true; this.line = 'up';
  }
  dieLine() { this.sim.say(`${this.key} line dies silently`); this.line = 'dead'; }

  /** The versions of the open workflow, as the Versions dialog reaches them. */
  versions(): VersionStore {
    const services = {
      getActiveWorkflow: () => this.api.current!.activeWorkflow, cloudRows: () => this.api.current!.cloudRows,
    };
    this.m.commands.setCommandContext({ activeWorkflowId: 'wf', canvas: null, services } as unknown as CommandContext);
    const kept = this.m.versions.versionsOf('wf');
    if (!kept.store) throw new Error(`no versions: ${kept.why}`);
    return kept.store;
  }

  dialogs() { return this.m.dialogs.getDialogSnapshot(); }
  answer(value: string | null, index = 0) {
    const dialog = this.dialogs()[index];
    this.sim.say(`${this.key} answers "${String(dialog.message).slice(0, 60)}" with ${value}`);
    this.questions.push(String(value));
    act(() => this.m.dialogs.resolveDialog(dialog.id, value));
  }
}

export const nodesOf = (wf: { nodes?: WorkflowNode[] } | null | undefined): Record<string, string> => (
  Object.fromEntries((wf?.nodes ?? []).map(n => [n.id, String(n.params.v)]).sort(([a], [b]) => (a < b ? -1 : 1)))
);
export const roomNodesOf = (room: Room): Record<string, string> => Object.fromEntries(
  Array.from(room.doc.getMap('nodes').entries()).map(([id, n]) => [id, String((n as WorkflowNode).params.v)]).sort(([a], [b]) => (a < b ? -1 : 1)),
);
export const rowNodesOf = (sim: Sim, id = 'wf') => nodesOf(sim.rows.get(id)?.definition as never);

export function seedRow(sim: Sim, nodes: Record<string, string>, name = 'Team workflow') {
  sim.rows.set('wf', {
    id: 'wf', name, description: null, updatedAt: sim.revision(),
    definition: { version: '2.0', app: 'bionodulo', nodes: Object.entries(nodes).map(([id, v]) => ({ id, type: 'fastqc', position: [0, 0], params: { v } })), edges: [], outputs: {}, parameters: [], comments: [] },
  });
}
