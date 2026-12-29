// Cloud saves and runs, and the undo history around them: a run executes what
// the tab held when Run was pressed, a tab that left its room does not
// overwrite a teammate, and every way out of a conflict can be undone.
import { act, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import { Provider, createStore, getDefaultStore } from 'jotai';
import {
  createElement, createRef, forwardRef, useImperativeHandle, useRef, useState, type ReactNode, type RefObject,
} from 'react';
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import type { ObjectInfo, Workflow, WorkflowNode } from '../types';

const website = vi.hoisted(() => ({
  createCloudWorkflow: vi.fn(), getCloudWorkflow: vi.fn(), listCloudWorkflows: vi.fn(), saveCloudWorkflow: vi.fn(),
  submitCloudRun: vi.fn(),
}));
vi.mock('../api/website', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/website')>()), ...website,
}));
vi.mock('../api/client', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/client')>()),
  apiGet: vi.fn(), apiGetText: vi.fn(), apiPost: vi.fn(),
}));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));

import { apiGet, apiGetText, apiPost } from '../api/client';
import { submitCloudRun, type CloudRunHost } from '../api/runs';
import type { WorkflowRow } from '@bionodulo/contract';
import { CloudRunSubmissionError, rowToWorkflow, WebsiteApiError, workflowDefinition } from '../api/website';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import WorkflowCanvas from '../components/canvas/WorkflowCanvas';
import { templateLinkFillsOpenTab } from '../components/panels/templateReplace';
import { CloudSaveQueue, LIVE_ROOM_WINS, STAMP_WAIT_MS, storedContentId, type CloudSaveHost } from '../features/workflow/cloudSaveQueue';
import '../features/workflow/newest';
import { WorkflowDocuments, type WorkflowHistorySnapshot } from '../features/workflow/documents';
import { emptyWorkflow, normalizeWorkflow, workflowSaveKey, type OpenWorkflow } from '../features/workflow/openWorkflow';
import { useOwnedWorkflowHistory } from '../hooks/workflow/useOwnedWorkflowHistory';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { setLanguage } from '../i18n';
import { cloudConfigAtom } from '../state/appAtoms';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { writeOpenWorkflows } from '../state/openWorkflows';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import { withWorkflowId } from '../utils/workflowId';
import { measureCanvasInTests } from './helpers/canvasHarness';
import { installTestCommands } from './helpers/commands';

measureCanvasInTests();

const CONTEXT = { expectedUserId: 'user-a', expectedTeamId: 'team-a' };
const SCOPE = 'user-a.team-a';
const START = '2026-11-19T10:00:00.000Z';

function workflow(id: string, name = id, threads = 4): OpenWorkflow {
  return normalizeWorkflow({
    id, version: '2.0', app: 'bionodulo', name, description: '',
    nodes: [{ id: 'align', type: 'bwa_mem', position: [10, 20], params: { preset: 'short reads', threads } }],
    edges: [], outputs: {}, parameters: [],
  });
}

function graph(id: string, name: string, nodeIds: string[]): OpenWorkflow {
  return normalizeWorkflow({
    id, version: '2.0', app: 'bionodulo', name, description: '',
    nodes: nodeIds.map((nodeId, index) => ({ id: nodeId, type: 'bwa_mem', position: [index * 240, 0], params: {} })),
    edges: [], outputs: {}, parameters: [],
  });
}

/** What the website's store makes of a definition: the same values, with the keys of every object in its own order. */
function asStored(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(asStored);
  if (!value || typeof value !== 'object') return value;
  const fields = value as Record<string, unknown>;
  return Object.fromEntries(Object.keys(fields)
    .sort((a, b) => a.length - b.length || (a < b ? -1 : 1))
    .map(name => [name, asStored(fields[name])]));
}

type Scope = { expectedUserId?: string; expectedTeamId?: string; expectedUpdatedAt?: string };
type CreateOptions = { clientRequestId: string; workflow: Workflow };

/**
 * The website's workflow rows as far as saving and running use them. A PUT or
 * a run that names a revision is refused with 409 unless the row is at it,
 * every accepted PUT moves the revision, the name is trimmed and the
 * definition comes back with its keys reordered. A row that does not exist
 * answers 404. A run executes the definition the row holds when it is
 * accepted, and that is what `runs` records.
 */
function fakeWebsite(initial: OpenWorkflow | null) {
  let clock = Date.parse(START);
  const tick = () => new Date(clock += 1000).toISOString();
  const stored = (wf: Workflow, updatedAt: string, id: string): WorkflowRow => ({
    id, name: (wf.name || 'Untitled').trim(), description: wf.description?.trim() || null,
    definition: asStored(JSON.parse(JSON.stringify(workflowDefinition(wf)))) as WorkflowRow['definition'], updatedAt,
  });
  const rows = new Map<string, WorkflowRow>();
  if (initial) rows.set(initial.id, stored(initial, START, initial.id));
  const createdBy = new Map<string, string>();
  const puts: Array<{ status: number | 'unreachable'; id: string; name: string; expected?: string }> = [];
  const runs: Array<{ status: number; expected?: string; ranName?: string; ranThreads?: unknown; ranNodes?: string[] }> = [];
  let unreachable = false;
  let strayNotFound = false;
  let listFails = false;
  let listHeld: Promise<void> | null = null;

  const list = () => [...rows.values()].map(row => ({ id: row.id, name: row.name, description: row.description }));
  website.listCloudWorkflows.mockImplementation(async () => {
    if (listHeld) await listHeld;
    if (unreachable || listFails) throw new TypeError('Failed to fetch');
    return list();
  });
  website.getCloudWorkflow.mockImplementation(async (id: string) => {
    if (unreachable) throw new TypeError('Failed to fetch');
    const row = rows.get(id);
    if (!row) throw new WebsiteApiError('Workflow not found', 404);
    return rowToWorkflow(structuredClone(row));
  });
  website.createCloudWorkflow.mockImplementation(async (name: string, options: CreateOptions) => {
    if (unreachable) throw new TypeError('Failed to fetch');
    let id = createdBy.get(options.clientRequestId);
    if (!id) {
      id = `row-${createdBy.size + 1}`;
      createdBy.set(options.clientRequestId, id);
      rows.set(id, stored({ ...options.workflow, name }, tick(), id));
    }
    return rowToWorkflow(structuredClone(rows.get(id)!));
  });
  website.saveCloudWorkflow.mockImplementation(async (wf: Workflow, context?: Scope) => {
    const put = { id: wf.id!, name: wf.name, expected: context?.expectedUpdatedAt };
    if (unreachable) {
      puts.push({ ...put, status: 'unreachable' });
      throw new TypeError('Failed to fetch');
    }
    const row = rows.get(wf.id!);
    if (!row || strayNotFound) {
      strayNotFound = false;
      puts.push({ ...put, status: 404 });
      throw new WebsiteApiError('Workflow not found', 404);
    }
    if (context?.expectedUpdatedAt !== undefined && Date.parse(context.expectedUpdatedAt) !== Date.parse(row.updatedAt!)) {
      puts.push({ ...put, status: 409 });
      throw new WebsiteApiError('Workflow changed since it was opened.', 409);
    }
    rows.set(row.id, stored(wf, tick(), row.id));
    puts.push({ ...put, status: 200 });
    return structuredClone(rows.get(row.id)!);
  });
  website.submitCloudRun.mockImplementation(async (
    id: string, _compute: unknown, _inputs: unknown, _parameters: unknown, expected?: string,
  ) => {
    const row = rows.get(id);
    if (!row) throw new CloudRunSubmissionError('Workflow not found', false, id, 404);
    if (expected !== undefined && Date.parse(expected) !== Date.parse(row.updatedAt!)) {
      runs.push({ status: 409, expected });
      throw new CloudRunSubmissionError('Workflow changed after run review.', false, id, 409);
    }
    const nodes = row.definition.nodes as Array<{ id: string; params: { threads?: unknown } }>;
    runs.push({ status: 200, expected, ranName: row.name, ranThreads: nodes[0]?.params.threads, ranNodes: nodes.map(node => node.id) });
    return { runId: `run-${runs.length}` };
  });

  const only = () => rows.get(initial!.id)!;
  return {
    puts, runs,
    row: (id = initial!.id) => rows.get(id),
    rows: () => [...rows.values()],
    revision: () => only().updatedAt!,
    accepted: () => runs.filter(run => run.status === 200),
    /** Requests do not reach the website at all. */
    setUnreachable(value: boolean) { unreachable = value; },
    /** Someone else saves the row from outside this editor and its room. */
    saveElsewhere(wf: Workflow) { rows.set(wf.id!, stored(wf, tick(), wf.id!)); },
    /** A teammate deletes the row. */
    deleteRow(id = initial!.id) { rows.delete(id); },
    /** The next save is answered "not found" although the row exists (something in front of the website). */
    answerNotFoundOnce() { strayNotFound = true; },
    setListFails(value: boolean) { listFails = value; },
    /** The team's list is answered only when the returned function is called. */
    holdList() {
      let release!: () => void;
      listHeld = new Promise(resolve => { release = resolve; });
      return () => { listHeld = null; release(); };
    },
  };
}

type Site = ReturnType<typeof fakeWebsite>;

/** The real queue and documents of one editor, and Run wired to them as the editor wires it. */
function editor() {
  const documents = new WorkflowDocuments();
  const onCreated = vi.fn();
  const host: CloudSaveHost = { documents, isMounted: () => true, currentScope: () => SCOPE, setRequestId: vi.fn(), onCreated };
  const queue = new CloudSaveQueue(SCOPE, CONTEXT, host);
  const runHost: CloudRunHost = {
    ensureOwner: () => undefined,
    persist: async wf => {
      await queue.saveNow(wf as OpenWorkflow);
      return { id: wf.id!, revision: queue.revision(wf.id!) };
    },
    currentRevision: wf => queue.revisionForRun(wf as OpenWorkflow),
  };
  return { documents, queue, onCreated, run: (wf: OpenWorkflow) => submitCloudRun(wf, undefined, runHost) };
}

/**
 * A tab that counts as saved is at a revision of its row, and the row holds
 * the tab's saved content there: what a run naming that revision executes.
 */
function expectSavedStateIsTrue(documents: WorkflowDocuments, site: Site, id = 'wf') {
  const row = site.row(id)!;
  if (documents.updatedAt(id) !== row.updatedAt) return;
  expect(storedContentId(documents.savedKey(id)!)).toBe(storedContentId(workflowSaveKey(rowToWorkflow(structuredClone(row)))));
}

async function settle(milliseconds = 0) {
  await vi.advanceTimersByTimeAsync(milliseconds);
}

const signedOutConfig = {
  editorMode: true, user: null, team: null,
  accountUrl: null, clerkPublishableKey: null, oauth: null,
};
const accountA = { user: { id: 'user-a', name: 'A', email: 'a@example.test' }, team: { id: 'team-a', name: 'A' } };

function editorStore(signedIn: boolean) {
  const store = createStore();
  store.set(cloudConfigAtom, signedIn ? { ...signedOutConfig, ...accountA } : signedOutConfig);
  const wrapper = ({ children }: { children: ReactNode }) => createElement(Provider, { store }, children);
  return { store, wrapper };
}

/** The cloud editor of user-a in team-a. */
function cloudEditor() {
  return renderHook(() => useWorkflow(), { wrapper: editorStore(true).wrapper });
}

const notice = (id: string) => getNotificationsSnapshot().find(notification => notification.id === `cloud-save-${id}`);

async function press(id: string, label: string) {
  const action = notice(id)!.actions.find(candidate => candidate.label === label)!;
  await act(async () => { action.onClick(`cloud-save-${id}`); });
}

/** The rule from before a room's stamp decided: in a live room every row counts as a save of the room. */
function withLiveRoomWinning(cases: () => void) {
  describe('while a live room wins over every row (LIVE_ROOM_WINS)', () => {
    beforeEach(() => { CloudSaveQueue.liveRoomWins = true; });
    afterEach(() => { CloudSaveQueue.liveRoomWins = LIVE_ROOM_WINS; });
    cases();
  });
}

describe('a cloud run executes what the tab held when Run was pressed', () => {
  const loaded = workflow('wf', 'Loaded', 4);
  const outside = workflow('wf', 'Loaded', 64);
  let site: Site;

  beforeEach(() => {
    vi.useFakeTimers();
    vi.resetAllMocks();
    site = fakeWebsite(loaded);
  });
  afterEach(() => vi.useRealTimers());

  it('K13 in a live room, right after a colleague\'s save: the tab\'s content is written first and is what runs', async () => {
    const { queue, documents, run } = editor();
    queue.trackServerRow(loaded, START);
    queue.setShared('wf');
    // A colleague in the room saved their form of the merged content, and their tab stamped the room with it.
    site.saveElsewhere(outside);
    const theirs = site.revision();
    documents.noteRoomStamp('wf', theirs);

    const record = await run(loaded);
    expect(record.run_id).toBe('run-2');
    expect(site.runs).toEqual([
      { status: 409, expected: START },
      { status: 200, expected: site.revision(), ranName: 'Loaded', ranThreads: 4, ranNodes: ['align'] },
    ]);
    expect(site.puts).toEqual([{ status: 200, id: 'wf', name: 'Loaded', expected: theirs }]);
    expect(documents.isConflicted('wf')).toBe(false);
    expectSavedStateIsTrue(documents, site);
  });

  it('K13 in a live room, after a write to the row from outside the room: no run, nothing is written, and the tab is in conflict', async () => {
    const { queue, documents, run } = editor();
    queue.trackServerRow(loaded, START);
    queue.setShared('wf');
    // update_workflow from an MCP conversation, or an editor that is not in the room: no stamp follows it.
    site.saveElsewhere(outside);
    const theirs = site.revision();

    const refused = expect(run(loaded)).rejects.toThrow('This workflow was changed elsewhere');
    await settle(STAMP_WAIT_MS + 200);
    await refused;
    expect(site.accepted()).toEqual([]);
    expect(site.puts).toEqual([]);
    expect(documents.isConflicted('wf')).toBe(true);
    expect(site.row()!.updatedAt).toBe(theirs);
  });

  it('K13 in a live room, a colleague\'s stamp that arrives a moment after the refusal lets the run go on', async () => {
    const { queue, documents, run } = editor();
    queue.trackServerRow(loaded, START);
    queue.setShared('wf');
    site.saveElsewhere(outside);
    const theirs = site.revision();

    const started = run(loaded);
    await settle(300);
    documents.noteRoomStamp('wf', theirs);
    await settle(200);
    await started;
    expect(site.accepted()).toHaveLength(1);
    expect(site.puts).toEqual([{ status: 200, id: 'wf', name: 'Loaded', expected: theirs }]);
    expect(documents.isConflicted('wf')).toBe(false);
  });

  withLiveRoomWinning(() => it('in a live room, after a write to the row from outside the room: the tab\'s content is written first and is what runs', async () => {
    const { queue, documents, run } = editor();
    queue.trackServerRow(loaded, START);
    queue.setShared('wf');
    // update_workflow from an MCP conversation, or an editor that is not in the room.
    site.saveElsewhere(outside);
    const theirs = site.revision();

    const record = await run(loaded);
    expect(record.run_id).toBe('run-2');
    expect(site.runs).toEqual([
      { status: 409, expected: START },
      { status: 200, expected: site.revision(), ranName: 'Loaded', ranThreads: 4, ranNodes: ['align'] },
    ]);
    // Last writer wins, as for a save in the room: one write, against the revision the outside write left.
    expect(site.puts).toEqual([{ status: 200, id: 'wf', name: 'Loaded', expected: theirs }]);
    expect(documents.isConflicted('wf')).toBe(false);
    expect(queue.getStates()).toEqual({});
    expect(documents.savedKey('wf')).toBe(workflowSaveKey(loaded));
    expect(documents.updatedAt('wf')).toBe(site.revision());
    expectSavedStateIsTrue(documents, site);
  }));

  it('in a live room, still runs against a row that a room save only wrote again', async () => {
    const { queue, documents, run } = editor();
    queue.trackServerRow(loaded, START);
    queue.setShared('wf');
    site.saveElsewhere({ ...loaded, nodes: loaded.nodes.map(node => ({ ...node })) });

    await run(loaded);
    expect(site.runs).toEqual([
      { status: 409, expected: START },
      { status: 200, expected: site.revision(), ranName: 'Loaded', ranThreads: 4, ranNodes: ['align'] },
    ]);
    expect(site.puts).toEqual([]);
    expectSavedStateIsTrue(documents, site);
  });

  it('in a live room, starts no run when the tab\'s content cannot be written first', async () => {
    const { queue, documents, run } = editor();
    queue.trackServerRow(loaded, START);
    queue.setShared('wf');
    site.saveElsewhere(outside);
    const theirs = site.revision();
    documents.noteRoomStamp('wf', theirs);
    website.saveCloudWorkflow.mockRejectedValue(new TypeError('Failed to fetch'));

    await expect(run(loaded)).rejects.toThrow('Failed to fetch');
    expect(site.accepted()).toEqual([]);
    expect(site.runs).toEqual([{ status: 409, expected: START }]);
    // The tab knows what its row holds, so it counts as unsaved, and its next run writes first again.
    expect(queue.getStates().wf).toMatchObject({ phase: 'error' });
    expect(queue.isDirty(loaded)).toBe(true);
    expect(documents.updatedAt('wf')).toBe(theirs);
    expectSavedStateIsTrue(documents, site);
    expect(site.row()!.updatedAt).toBe(theirs);
  });

  it('outside a room, refuses the run without a second submission and puts the tab in conflict', async () => {
    const { queue, documents, run } = editor();
    queue.trackServerRow(loaded, START);
    site.saveElsewhere(outside);
    const theirs = site.revision();

    await expect(run(loaded)).rejects.toThrow('This workflow was changed elsewhere');
    expect(site.runs).toEqual([{ status: 409, expected: START }]);
    expect(site.puts).toEqual([]);
    expect(documents.isConflicted('wf')).toBe(true);
    expect(documents.updatedAt('wf')).toBe(START);
    expect(site.row()).toMatchObject({ updatedAt: theirs });
  });

  it('after its room was left, does not run what the room left in the row but what the tab holds', async () => {
    const { queue, documents, run } = editor();
    queue.trackServerRow(loaded, START);
    queue.setShared('wf');
    // Written during the session by someone the room did not hand to this tab; the room's stamp names that save.
    site.saveElsewhere(outside);
    const left = site.revision();
    documents.noteRoomStamp('wf', left);
    queue.setShared(null);
    await settle();
    // The tab is not moved to a revision that holds something else.
    expect(documents.isRoomFed('wf')).toBe(false);
    expect(documents.updatedAt('wf')).toBe(START);
    expectSavedStateIsTrue(documents, site);

    await run(loaded);
    expect(site.accepted()).toEqual([
      { status: 200, expected: site.revision(), ranName: 'Loaded', ranThreads: 4, ranNodes: ['align'] },
    ]);
    expect(site.puts).toEqual([{ status: 200, id: 'wf', name: 'Loaded', expected: left }]);
    expect(documents.isConflicted('wf')).toBe(false);
    expectSavedStateIsTrue(documents, site);
  });

  it('after its room was left, refuses a run once someone wrote the row again', async () => {
    const { queue, documents, run } = editor();
    queue.trackServerRow(loaded, START);
    queue.setShared('wf');
    site.saveElsewhere({ ...loaded, name: 'Saved by the room' });
    queue.setShared(null);
    await settle();
    site.saveElsewhere(outside);

    await expect(run(loaded)).rejects.toThrow('This workflow was changed elsewhere');
    expect(site.accepted()).toEqual([]);
    expect(site.puts).toEqual([]);
    expect(documents.isConflicted('wf')).toBe(true);
    expect((site.row()!.definition.nodes as Array<{ params: { threads: number } }>)[0].params.threads).toBe(64);
  });

  it('runs what the tab holds after an own save whose answer was lost and an undo back to the saved content', async () => {
    const { queue, documents, run } = editor();
    queue.trackServerRow(loaded, START);
    // The save of an edit is stored, its answer never arrives.
    const save = website.saveCloudWorkflow.getMockImplementation()!;
    website.saveCloudWorkflow.mockImplementationOnce(async (...args: Parameters<typeof save>) => {
      await save(...args);
      throw new TypeError('Failed to fetch');
    });
    const edited = workflow('wf', 'Loaded', 16);
    queue.sync([edited], true);
    await settle(1200);
    expect(site.row()!.updatedAt).not.toBe(START);
    // Undo: the tab holds its saved content again and counts as saved, at the revision it knows.
    queue.sync([loaded], true);
    expect(queue.getStates()).toEqual({});

    await run(loaded);
    expect(site.accepted()).toEqual([
      { status: 200, expected: site.revision(), ranName: 'Loaded', ranThreads: 4, ranNodes: ['align'] },
    ]);
    expect(documents.isConflicted('wf')).toBe(false);
    expectSavedStateIsTrue(documents, site);
  });

  it('does not count as saved at the revision of someone else\'s room save when its own resend failed', async () => {
    const { queue, documents } = editor();
    queue.trackServerRow(loaded, START);
    queue.setShared('wf');
    site.saveElsewhere({ ...loaded, name: 'Saved by the room' });
    const theirs = site.revision();
    documents.noteRoomStamp('wf', theirs);
    // The refused save is sent again against the room's revision, and that request is lost.
    const save = website.saveCloudWorkflow.getMockImplementation()!;
    website.saveCloudWorkflow
      .mockImplementationOnce((...args: Parameters<typeof save>) => save(...args))
      .mockRejectedValueOnce(new TypeError('Failed to fetch'));
    queue.sync([{ ...loaded, name: 'Mine' }], true);
    await settle(1200);
    expect(queue.getStates().wf).toMatchObject({ phase: 'error' });
    expect(documents.updatedAt('wf')).toBe(theirs);

    // Undo back to what the tab had saved: the row holds the room's save, so the tab is not saved.
    queue.sync([loaded], true);
    expect(queue.isDirty(loaded)).toBe(true);
    expectSavedStateIsTrue(documents, site);
    await settle(1200);
    expect(site.row()).toMatchObject({ name: 'Loaded' });
    expect(queue.getStates()).toEqual({});
    expectSavedStateIsTrue(documents, site);
  });
});

describe('a cloud run from the editor\'s Run, in a live room', () => {
  const loaded = workflow('wf', 'Loaded', 4);
  let site: Site;

  beforeEach(() => {
    vi.resetAllMocks();
    localStorage.clear();
    dismissAllNotifications();
    site = fakeWebsite(loaded);
    writeOpenWorkflows(['wf'], SCOPE, 'wf');
  });
  afterEach(() => dismissAllNotifications());

  it('starts no run after a write from outside the room, and says that someone else changed the workflow', async () => {
    const { result } = cloudEditor();
    await waitFor(() => expect(result.current.activeWorkflow.name).toBe('Loaded'));
    act(() => result.current.setSharedWorkflow('wf'));
    site.saveElsewhere(workflow('wf', 'Loaded', 64));
    const outside = site.revision();

    await act(async () => { await result.current.submitRun(result.current.activeWorkflow).catch(() => undefined); });
    expect(site.accepted()).toEqual([]);
    expect(site.row()!.updatedAt).toBe(outside);
    expect(result.current.saveStateOf('wf')).toBe('conflict');
  }, 15_000);

  withLiveRoomWinning(() => it('executes the workflow on screen after a write from outside the room, and leaves the tab saved', async () => {
    const { result } = cloudEditor();
    await waitFor(() => expect(result.current.activeWorkflow.name).toBe('Loaded'));
    act(() => result.current.setSharedWorkflow('wf'));
    site.saveElsewhere(workflow('wf', 'Loaded', 64));

    await act(async () => { await result.current.submitRun(result.current.activeWorkflow); });
    expect(site.accepted()).toEqual([
      { status: 200, expected: site.revision(), ranName: 'Loaded', ranThreads: 4, ranNodes: ['align'] },
    ]);
    expect(site.runs).toHaveLength(2);
    expect(result.current.dirtyIds.size).toBe(0);
    expect(notice('wf')).toBeUndefined();
  }));
});

describe('a tab whose room was left while the row could not be read', () => {
  const loaded = workflow('wf', 'Loaded', 4);
  const theirs = workflow('wf', 'Loaded', 64);
  let site: Site;

  /** A live room, then the connection drops: the room is left and the row cannot be read. */
  async function afterFailedLeave() {
    const tab = editor();
    tab.queue.trackServerRow(loaded, START);
    tab.queue.setShared('wf');
    site.setUnreachable(true);
    tab.queue.setShared(null);
    await settle();
    site.setUnreachable(false);
    return tab;
  }

  beforeEach(() => {
    vi.useFakeTimers();
    vi.resetAllMocks();
    site = fakeWebsite(loaded);
  });
  afterEach(() => vi.useRealTimers());

  it('stays marked as fed by its room, at its own revision: the next refused save is judged by what the room is known to have saved', async () => {
    const { documents } = await afterFailedLeave();
    expect(documents.isRoomFed('wf')).toBe(true);
    expect(documents.updatedAt('wf')).toBe(START);
  });

  it('does not write over a teammate\'s later save from outside the room: one refused write and a conflict', async () => {
    const { queue, documents } = await afterFailedLeave();
    site.saveElsewhere(theirs);
    const saved = site.revision();

    queue.sync([{ ...loaded, name: 'Mine (stale tab)' }], true);
    await settle(1200);
    expect(site.puts).toEqual([{ status: 409, id: 'wf', name: 'Mine (stale tab)', expected: START }]);
    expect(documents.isConflicted('wf')).toBe(true);
    expect(queue.getStates().wf).toMatchObject({ phase: 'error', conflict: true });
    expect(site.row()).toMatchObject({ name: 'Loaded', updatedAt: saved });
    expect((site.row()!.definition.nodes as Array<{ params: { threads: number } }>)[0].params.threads).toBe(64);
  });

  it('does not run the teammate\'s save either: the run is refused and costs nothing', async () => {
    const { documents, run } = await afterFailedLeave();
    site.saveElsewhere(theirs);

    await expect(run(loaded)).rejects.toThrow('This workflow was changed elsewhere');
    expect(site.runs).toEqual([{ status: 409, expected: START }]);
    expect(site.puts).toEqual([]);
    expect(documents.isConflicted('wf')).toBe(true);
  });

  it('follows the same rule for a run pressed before the leave is settled', async () => {
    const { queue, documents, run } = editor();
    queue.trackServerRow(loaded, START);
    queue.setShared('wf');
    site.saveElsewhere(theirs);
    // The room is left; its read of the row fails, the run's own requests get through.
    website.getCloudWorkflow.mockRejectedValueOnce(new TypeError('Failed to fetch'));
    queue.setShared(null);

    await expect(run(loaded)).rejects.toThrow('This workflow was changed elsewhere');
    expect(site.accepted()).toEqual([]);
    expect(site.puts).toEqual([]);
    expect(documents.isConflicted('wf')).toBe(true);
  });

  it('still goes on from its own save whose answer was lost', async () => {
    const tab = editor();
    tab.queue.trackServerRow(loaded, START);
    tab.queue.setShared('wf');
    const save = website.saveCloudWorkflow.getMockImplementation()!;
    website.saveCloudWorkflow.mockImplementationOnce(async (...args: Parameters<typeof save>) => {
      await save(...args);
      throw new TypeError('Failed to fetch');
    });
    const mine = { ...loaded, name: 'Mine' };
    tab.queue.sync([mine], true);
    await settle(1200);
    site.setUnreachable(true);
    tab.queue.setShared(null);
    await settle();
    site.setUnreachable(false);

    tab.queue.sync([{ ...mine, name: 'Mine, edited' }], true);
    await settle(1200);
    expect(tab.documents.isConflicted('wf')).toBe(false);
    expect(site.row()).toMatchObject({ name: 'Mine, edited' });
    expect(tab.queue.getStates()).toEqual({});
  });

  it('is fed by a live room again when it comes back into one', async () => {
    const { queue, documents } = await afterFailedLeave();
    queue.setShared('wf');
    expect(documents.isRoomFed('wf')).toBe(true);
    site.saveElsewhere({ ...loaded, name: 'Saved by the room' });
    documents.noteRoomStamp('wf', site.revision());
    queue.sync([{ ...loaded, name: 'Merged' }], true);
    await settle(1200);
    expect(site.puts.map(put => put.status)).toEqual([409, 200]);
    expect(documents.isConflicted('wf')).toBe(false);
  });
});

describe('a workflow row that a teammate deleted', () => {
  const loaded = workflow('wf', 'Loaded', 4);
  const mine = { ...loaded, name: 'Mine' };
  let site: Site;

  beforeEach(() => {
    vi.useFakeTimers();
    vi.resetAllMocks();
    localStorage.clear();
    site = fakeWebsite(loaded);
  });
  afterEach(() => vi.useRealTimers());

  it('is told apart from a failed save, and nothing more is sent for it', async () => {
    const { queue, documents } = editor();
    queue.trackServerRow(loaded, START);
    site.deleteRow();
    queue.sync([mine], true);
    await settle(1200);
    expect(site.puts).toEqual([{ status: 404, id: 'wf', name: 'Mine', expected: START }]);
    expect(queue.getStates().wf).toEqual({ key: workflowSaveKey(mine), phase: 'error', gone: true });
    expect(queue.isGone('wf')).toBe(true);
    expect(queue.isServerBacked('wf')).toBe(false);
    expect(documents.isConflicted('wf')).toBe(false);

    // The state follows the tab's content, and a further edit sends nothing to the row that is gone.
    const more = { ...mine, name: 'Mine, edited' };
    queue.sync([more], true);
    await settle(5000);
    expect(queue.getStates().wf).toEqual({ key: workflowSaveKey(more), phase: 'error', gone: true });
    expect(site.puts).toHaveLength(1);
    await expect(queue.saveNow(more)).rejects.toThrow('deleted');
    expect(site.puts).toHaveLength(1);
  });

  it('gets a new row when the user asks, once, and the tab goes on under it', async () => {
    const { queue, documents, onCreated } = editor();
    queue.trackServerRow(loaded, START);
    site.deleteRow();
    queue.sync([mine], true);
    await settle(1200);

    queue.retry(mine);
    queue.retry(mine);
    await settle();
    expect(website.createCloudWorkflow).toHaveBeenCalledOnce();
    expect(onCreated).toHaveBeenCalledWith('wf', 'row-1', false);
    expect(site.row('row-1')).toMatchObject({ name: 'Mine' });
    expect(site.puts).toHaveLength(1);
    expect(queue.getStates()).toEqual({});
    expect(queue.isGone('wf')).toBe(false);
    expect(queue.isServerBacked('row-1')).toBe(true);
    expect(documents.updatedAt('row-1')).toBe(site.row('row-1')!.updatedAt);
    expectSavedStateIsTrue(documents, site, 'row-1');
  });

  it('offers the copy again when the new row could not be created', async () => {
    const { queue } = editor();
    queue.trackServerRow(loaded, START);
    site.deleteRow();
    queue.sync([mine], true);
    await settle(1200);
    site.setUnreachable(true);
    queue.retry(mine);
    await settle();
    expect(queue.getStates().wf).toMatchObject({ phase: 'error', gone: true });
    site.setUnreachable(false);
    queue.retry(mine);
    await settle();
    expect(site.rows().map(row => row.name)).toEqual(['Mine']);
    expect(queue.getStates()).toEqual({});
  });

  it('is not assumed when "not found" did not come from the website, or the team\'s list cannot be read', async () => {
    const { queue } = editor();
    queue.trackServerRow(loaded, START);
    site.answerNotFoundOnce();
    queue.sync([mine], true);
    await settle(1200);
    expect(queue.getStates().wf).toEqual({ key: workflowSaveKey(mine), phase: 'error' });
    expect(queue.isServerBacked('wf')).toBe(true);
    // Retry saves it.
    queue.retry(mine);
    await settle(10);
    expect(site.row()).toMatchObject({ name: 'Mine' });
    expect(queue.getStates()).toEqual({});

    site.deleteRow();
    site.setListFails(true);
    const again = { ...mine, name: 'Mine again' };
    queue.sync([again], true);
    await settle(1200);
    expect(queue.getStates().wf).toEqual({ key: workflowSaveKey(again), phase: 'error' });
    site.setListFails(false);
    queue.retry(again);
    await settle(10);
    expect(queue.getStates().wf).toMatchObject({ gone: true });
  });

  it('is still known as deleted after the account was switched away and back', async () => {
    const first = editor();
    first.queue.trackServerRow(loaded, START);
    site.deleteRow();
    first.queue.sync([mine], true);
    await settle(1200);
    const parked = first.queue.park();

    const documents = first.documents;
    const host: CloudSaveHost = { documents, isMounted: () => true, currentScope: () => SCOPE, setRequestId: vi.fn(), onCreated: vi.fn() };
    const back = new CloudSaveQueue(SCOPE, CONTEXT, host);
    back.restore(parked, [mine]);
    expect(back.isGone('wf')).toBe(true);
    expect(back.getStates().wf).toMatchObject({ phase: 'error', gone: true });
    back.retry(mine);
    await settle();
    expect(site.rows().map(row => row.name)).toEqual(['Mine']);
  });
});

describe('a deleted workflow, in the editor', () => {
  const loaded = workflow('wf', 'Loaded', 4);
  let site: Site;

  async function withDeletedRow() {
    const hook = cloudEditor();
    await waitFor(() => expect(hook.result.current.activeWorkflow.name).toBe('Loaded'));
    site.deleteRow();
    act(() => hook.result.current.updateWorkflow(0, { name: 'Mine', description: 'my notes' }));
    await waitFor(() => expect(notice('wf')).toMatchObject({ title: 'This workflow was deleted' }), { timeout: 4000 });
    return hook;
  }

  beforeEach(() => {
    vi.resetAllMocks();
    localStorage.clear();
    dismissAllNotifications();
    site = fakeWebsite(loaded);
    writeOpenWorkflows(['wf'], SCOPE, 'wf');
  });
  afterEach(() => dismissAllNotifications());

  it('says so and offers to save the tab\'s content as a copy, which the tab then is', async () => {
    const { result } = await withDeletedRow();
    expect(notice('wf')!.actions.map(action => action.label)).toEqual(['Save mine as a copy']);
    expect(result.current.dirtyIds.has('wf')).toBe(true);
    expect(site.puts.filter(put => put.status === 404)).toHaveLength(1);

    await press('wf', 'Save mine as a copy');
    await waitFor(() => expect(result.current.activeWorkflow.id).toBe('row-1'));
    expect(result.current.workflows).toHaveLength(1);
    expect(result.current.activeWorkflow).toMatchObject({ name: 'Mine', description: 'my notes' });
    expect(site.row('row-1')).toMatchObject({ name: 'Mine', description: 'my notes' });
    await waitFor(() => expect(result.current.dirtyIds.size).toBe(0));
    expect(notice('wf')).toBeUndefined();
    expect(site.puts.filter(put => put.status === 404)).toHaveLength(1);

    // It is saved like any workflow from here on.
    act(() => result.current.updateWorkflow(0, { name: 'Mine, edited' }));
    await waitFor(() => expect(site.row('row-1')).toMatchObject({ name: 'Mine, edited' }), { timeout: 4000 });
  });

  it('keeps the tab\'s content over a reload, as a workflow of its own', async () => {
    const first = await withDeletedRow();
    first.unmount();
    dismissAllNotifications();

    const { result } = cloudEditor();
    await waitFor(() => expect(result.current.cloudRestored).toBe(true));
    await waitFor(() => expect(site.rows()).toHaveLength(1));
    expect(result.current.workflows.map(wf => [wf.name, wf.description, wf.nodes.length])).toEqual([['Mine', 'my notes', 1]]);
    expect(site.rows()[0]).toMatchObject({ name: 'Mine', description: 'my notes' });
  });
});

describe('edits made while the account\'s tabs are restored', () => {
  let site: Site;

  beforeEach(() => {
    vi.resetAllMocks();
    localStorage.clear();
    dismissAllNotifications();
  });
  afterEach(() => dismissAllNotifications());

  const typed = {
    description: 'typed while the tabs were restored',
    nodes: [{ id: 'n1', type: 'bwa_mem', position: [0, 0] as [number, number], params: {} }],
  };
  const summary = (wf: Workflow) => [wf.name, wf.description, wf.nodes.length];

  for (const team of ['an empty team', 'a team with a remembered tab'] as const) {
    it(`survive in work made while signed out, after a sign-in to ${team}`, async () => {
      site = fakeWebsite(team === 'an empty team' ? null : workflow('shared', 'Shared workflow'));
      if (team !== 'an empty team') writeOpenWorkflows(['shared'], SCOPE, 'shared');
      const { store, wrapper } = editorStore(false);
      const { result } = renderHook(() => useWorkflow(), { wrapper });
      act(() => result.current.updateWorkflow(0, { name: 'Made while signed out' }));

      // The sign-in completes in this page; the list of the account's workflows resolves late.
      const answerList = site.holdList();
      act(() => store.set(cloudConfigAtom, { ...signedOutConfig, ...accountA }));
      expect(result.current.workflows.map(wf => wf.name)).toEqual(['Made while signed out']);
      expect(result.current.cloudRestored).toBe(false);
      act(() => result.current.updateWorkflow(0, typed));

      await act(async () => { answerList(); });
      await waitFor(() => expect(result.current.cloudRestored).toBe(true));
      const draft = result.current.workflows.find(wf => wf.name === 'Made while signed out')!;
      expect(summary(draft)).toEqual(['Made while signed out', 'typed while the tabs were restored', 1]);
      expect(result.current.workflows).toHaveLength(team === 'an empty team' ? 1 : 2);

      // Its row is created from what the tab holds, not from the copy stored at sign-in.
      await waitFor(() => expect(site.rows().some(row => row.name === 'Made while signed out')).toBe(true));
      const row = site.rows().find(candidate => candidate.name === 'Made while signed out')!;
      expect(row.description).toBe('typed while the tabs were restored');
      expect(row.definition.nodes).toHaveLength(1);
      expect(website.createCloudWorkflow).toHaveBeenCalledOnce();
    });
  }

  it('leave a tab closed that was closed meanwhile', async () => {
    site = fakeWebsite(null);
    const { store, wrapper } = editorStore(false);
    const { result } = renderHook(() => useWorkflow(), { wrapper });
    act(() => result.current.updateWorkflow(0, { name: 'Made while signed out' }));
    const answerList = site.holdList();
    act(() => store.set(cloudConfigAtom, { ...signedOutConfig, ...accountA }));
    act(() => result.current.closeTab(0));

    await act(async () => { answerList(); });
    await waitFor(() => expect(result.current.cloudRestored).toBe(true));
    expect(result.current.workflows.map(wf => wf.name)).toEqual(['Untitled']);
    expect(website.createCloudWorkflow).not.toHaveBeenCalled();
  });

  it('survive in the blank tab the editor starts with', async () => {
    site = fakeWebsite(workflow('shared', 'Shared workflow'));
    writeOpenWorkflows(['shared'], SCOPE, 'shared');
    const answerList = site.holdList();
    const { result } = cloudEditor();
    act(() => result.current.updateWorkflow(0, { name: 'Started before the tabs came', ...typed }));

    await act(async () => { answerList(); });
    await waitFor(() => expect(result.current.cloudRestored).toBe(true));
    expect(result.current.workflows.map(wf => wf.name)).toEqual(['Shared workflow', 'Started before the tabs came']);
    await waitFor(() => expect(site.rows().map(row => row.name)).toEqual(['Shared workflow', 'Started before the tabs came']));
  });

  it('do not keep the untouched blank tab the editor starts with', async () => {
    site = fakeWebsite(workflow('shared', 'Shared workflow'));
    writeOpenWorkflows(['shared'], SCOPE, 'shared');
    const { result } = cloudEditor();
    await waitFor(() => expect(result.current.cloudRestored).toBe(true));
    expect(result.current.workflows.map(wf => wf.name)).toEqual(['Shared workflow']);
  });
});

describe('Load latest can be undone, whatever put the content into the tab', () => {
  const loaded = graph('wf', 'Loaded', ['original']);
  const theirs = graph('wf', 'Theirs', ['their-step']);
  let site: Site;

  /** The cloud editor with the open tab's undo history bound to it the way App binds it. */
  function editorWithHistory() {
    return renderHook(() => {
      const tabs = useWorkflow();
      const [owner] = useState(() => ({}));
      const history = useOwnedWorkflowHistory({
        owner, documentId: tabs.activeWorkflow.id, workflow: tabs.activeWorkflow, getViewport: () => undefined,
        apply: state => tabs.updateWorkflow(tabs.activeIndex, {
          nodes: state.nodes, edges: state.edges, parameters: state.parameters,
        }),
      });
      return { tabs, history };
    }, { wrapper: editorStore(true).wrapper });
  }
  type Editor = ReturnType<typeof editorWithHistory>['result']['current'];
  const nodeIds = (current: Editor) => current.tabs.activeWorkflow.nodes.map(node => node.id);

  /** A teammate saved the row; `put` then brings content into the stale tab without a canvas edit. */
  async function replacedByLoadLatest(put: (current: Editor) => void) {
    const { result } = editorWithHistory();
    await waitFor(() => expect(result.current.tabs.activeWorkflow.name).toBe('Loaded'));
    site.saveElsewhere(theirs);
    act(() => put(result.current));
    await waitFor(() => expect(notice('wf')).toMatchObject({ title: 'Someone else changed this workflow' }), { timeout: 4000 });
    await press('wf', 'Load latest');
    await waitFor(() => expect(nodeIds(result.current)).toEqual(['their-step']));
    return result;
  }

  beforeEach(() => {
    vi.resetAllMocks();
    localStorage.clear();
    dismissAllNotifications();
    site = fakeWebsite(loaded);
    writeOpenWorkflows(['wf'], SCOPE, 'wf');
  });
  afterEach(() => dismissAllNotifications());

  it('brings back what the assistant\'s Apply put there', async () => {
    const applied = graph('assistant-proposal', 'Loaded', ['qc', 'trim', 'align']);
    const result = await replacedByLoadLatest(current => {
      current.tabs.setWorkflow(current.tabs.activeIndex, () => withWorkflowId(applied, current.tabs.activeWorkflow.id));
    });
    act(() => result.current.history.undo());
    expect(nodeIds(result.current)).toEqual(['qc', 'trim', 'align']);
    act(() => result.current.history.redo());
    expect(nodeIds(result.current)).toEqual(['their-step']);
  });

  it('brings back a template that was loaded into the open tab', async () => {
    const template = graph('template-rnaseq', 'RNA-seq quantification', ['fastp', 'salmon']);
    const result = await replacedByLoadLatest(current => {
      const shared = withWorkflowId(template, current.tabs.activeWorkflow.id);
      current.tabs.setWorkflow(current.tabs.activeIndex, () => shared);
      current.tabs.markSaved(normalizeWorkflow(shared));
    });
    act(() => result.current.history.undo());
    expect(nodeIds(result.current)).toEqual(['fastp', 'salmon']);
  });

  it('brings back an import that replaced the tab\'s content in a shared session', async () => {
    const imported = graph('imported-file', 'Imported', ['bwa', 'sort', 'index']);
    const result = await replacedByLoadLatest(current => {
      current.tabs.updateWorkflow(current.tabs.activeIndex, withWorkflowId(imported, current.tabs.activeWorkflow.id));
    });
    act(() => result.current.history.undo());
    expect(nodeIds(result.current)).toEqual(['bwa', 'sort', 'index']);
  });

  it('goes back first to the content that was replaced, then to the canvas edit before it', async () => {
    const { result } = editorWithHistory();
    await waitFor(() => expect(result.current.tabs.activeWorkflow.name).toBe('Loaded'));
    const edited = graph('wf', 'Loaded', ['original', 'canvas-edit']);
    act(() => { result.current.history.commitPatch({ nodes: edited.nodes }); });
    await waitFor(() => expect(site.row()!.definition.nodes).toHaveLength(2), { timeout: 4000 });
    site.saveElsewhere(theirs);
    const applied = graph('assistant-proposal', 'Loaded', ['qc', 'trim']);
    act(() => result.current.tabs.setWorkflow(result.current.tabs.activeIndex, () => withWorkflowId(applied, 'wf')));
    await waitFor(() => expect(notice('wf')).toMatchObject({ title: 'Someone else changed this workflow' }), { timeout: 4000 });
    await press('wf', 'Load latest');
    await waitFor(() => expect(nodeIds(result.current)).toEqual(['their-step']));

    act(() => result.current.history.undo());
    expect(nodeIds(result.current)).toEqual(['qc', 'trim']);
    act(() => result.current.history.undo());
    expect(nodeIds(result.current)).toEqual(['original', 'canvas-edit']);
    act(() => result.current.history.undo());
    expect(nodeIds(result.current)).toEqual(['original']);
  });

  it('keeps what a tab that is not on screen held when its newer revision is loaded', () => {
    const documents = new WorkflowDocuments();
    const owner = {};
    const applied: WorkflowHistorySnapshot[] = [];
    const hook = renderHook(({ id, wf }: { id: string; wf: Workflow }) => useOwnedWorkflowHistory({
      owner, documentId: id, workflow: wf, getViewport: () => undefined, apply: value => { applied.push(value); }, documents,
    }), { initialProps: { id: 'wf', wf: loaded as Workflow } });
    // Another tab comes on screen; meanwhile this one is filled (a build that goes on) and then replaced.
    hook.rerender({ id: 'other', wf: graph('other', 'Other', ['x']) });
    const filled = graph('wf', 'Loaded', ['original', 'built-while-away']);
    documents.contentReplaced('wf', filled);
    hook.rerender({ id: 'wf', wf: theirs });
    act(() => hook.result.current.undo());
    expect(applied.at(-1)!.nodes.map(node => node.id)).toEqual(['original', 'built-while-away']);
  });
});

describe('a template link and what counts as a blank tab', () => {
  const blank = emptyWorkflow();
  const comment = {
    id: 'c1', workflow_id: blank.id, node_id: null, parent_id: null, user_id: 'u', user_name: 'U', user_color: '#000',
    content: 'Ask Maria which reference genome to use before building this', resolved: false, created_at: '', updated_at: '',
    replies: [],
  };

  it('fills a tab that holds nothing of the person\'s', () => {
    expect(templateLinkFillsOpenTab(blank, false)).toBe(true);
    expect(templateLinkFillsOpenTab({ ...blank, comments: [], environment: {}, dependencies: {}, outputs: {} }, false)).toBe(true);
  });

  it.each([
    ['a comment', { comments: [comment] }],
    ['an environment', { environment: { name: 'rnaseq', channels: ['bioconda'] } }],
    ['dependencies', { dependencies: { samtools: '1.20' } }],
    ['outputs', { outputs: { report: 'multiqc.html' } }],
    ['a parameter', { parameters: [{ name: 'genome', type: 'STRING' }] }],
    ['a name of its own', { name: 'My plan' }],
    ['a note', { nodes: [{ id: 'n', type: 'note', position: [0, 0] as [number, number], params: { text: 'x' } }] }],
  ] as Array<[string, Partial<Workflow>]>)('does not replace a saved tab that holds only %s', (_what, held) => {
    expect(templateLinkFillsOpenTab({ ...blank, ...held }, false)).toBe(false);
  });
});

describe('how far a node is opened and the undo history', () => {
  const manyInfo: ObjectInfo = {
    many: {
      id: 'many', display_name: 'Many', category: 'utils',
      input_types: { optional: Object.fromEntries(Array.from({ length: 8 }, (_, i) => [`p${i + 1}`, { type: 'INT', default: 1 }])) },
      return_names: ['out'], return_types: ['STRING'],
    },
  };
  const many: WorkflowNode = {
    id: 'm', type: 'many', position: [0, 0], params: { p1: 3, p2: 1, p3: 1, p4: 1, p5: 1, p6: 1, p7: 1, p8: 1 },
  };

  interface AppHandle {
    canvas: WorkflowCanvasRef | null;
    node: () => WorkflowNode;
    undo: () => void;
    redo: () => void;
  }

  /** The real canvas with the real undo history, wired to each other the way App wires them. */
  const AppCanvas = forwardRef<AppHandle, { initial: Workflow }>(function AppCanvas({ initial }, ref) {
    const [current, setCurrent] = useState(initial);
    const latest = useRef(current);
    const [owner] = useState(() => ({}));
    const canvasRef = useRef<WorkflowCanvasRef>(null);
    const history = useOwnedWorkflowHistory({
      owner, documentId: initial.id!, workflow: current, getViewport: () => undefined,
      apply: step => {
        latest.current = { ...latest.current, nodes: step.nodes, edges: step.edges };
        setCurrent(latest.current);
      },
    });
    const change = (patch: Partial<Workflow>) => {
      if (!history.queuePatch(patch)) return;
      latest.current = { ...latest.current, ...patch };
      setCurrent(latest.current);
    };
    useImperativeHandle(ref, () => ({
      get canvas() { return canvasRef.current; },
      node: () => latest.current.nodes[0],
      undo: history.undo,
      redo: history.redo,
    }), [history.undo, history.redo]);
    return createElement(WorkflowCanvas, {
      ref: canvasRef, nodes: current.nodes, edges: current.edges, objectInfo: manyInfo,
      workflowId: initial.id, workflowName: 'Many',
      onNodesChange: (nodes: WorkflowNode[]) => change({ nodes }), onEdgesChange: (edges: Workflow['edges']) => change({ edges }),
      onPushHistory: history.pushHistory, onBeginHistory: history.begin, onEndHistory: history.end,
      snapToGrid: false, showMinimap: false,
    });
  });

  let count = 0;
  async function mount(): Promise<RefObject<AppHandle>> {
    const app = createRef<AppHandle>();
    const commands = installTestCommands({
      get canvas() { return app.current?.canvas ?? null; },
    });
    onTestFinished(commands.dispose);
    const initial: Workflow = {
      id: `opened-${(count += 1)}`, name: 'Many', app: 'bionodulo', version: '2.0', description: '',
      outputs: {}, nodes: [many], edges: [],
    };
    const view = render(createElement(AppCanvas, { ref: app, initial }));
    await waitFor(() => expect(view.container.querySelectorAll('.react-flow__node')).toHaveLength(1));
    return app as RefObject<AppHandle>;
  }

  async function setP1(app: RefObject<AppHandle>, value: number) {
    const field = screen.getByRole('textbox', { name: 'P1' });
    fireEvent.focus(field);
    fireEvent.change(field, { target: { value: String(value) } });
    fireEvent.blur(field);
    await waitFor(() => expect(app.current.node().params.p1).toBe(value));
  }

  /** A click on the row that opens or closes the parameters a node hides, with the mouse button going up as it does on a real click. */
  async function clickMore(app: RefObject<AppHandle>) {
    const before = app.current.node().ui?.paramsExpanded;
    fireEvent.click(screen.getByRole('button', { name: /7 more/ }));
    await waitFor(() => expect(app.current.node().ui?.paramsExpanded).not.toBe(before));
    fireEvent.mouseUp(window);
  }

  beforeEach(async () => {
    vi.resetAllMocks();
    for (const request of [apiGet, apiGetText, apiPost]) vi.mocked(request).mockRejectedValue(new Error('offline'));
    await setLanguage('en');
    getDefaultStore().set(resetSubgraphNavAtom);
  });

  it('opening "N more" is no undo step: one Undo after it restores the parameter edited before', async () => {
    const app = await mount();
    await setP1(app, 9);
    await clickMore(app);
    // Stored with the node, so the workflow keeps it.
    expect(app.current.node().ui?.paramsExpanded).toBe('more');

    act(() => app.current.undo());
    expect(app.current.node().params.p1).toBe(3);
    act(() => app.current.redo());
    expect(app.current.node().params.p1).toBe(9);
    // Coming back to the step shows the node as it was left.
    expect(app.current.node().ui?.paramsExpanded).toBe('more');
  });

  it('opening and closing it 50 times leaves the earlier steps undoable', { timeout: 60_000 }, async () => {
    const app = await mount();
    await setP1(app, 9);
    await setP1(app, 12);
    for (let click = 0; click < 50; click += 1) await clickMore(app);
    expect(app.current.node().ui?.paramsExpanded).toBeUndefined();

    act(() => app.current.undo());
    expect(app.current.node().params.p1).toBe(9);
    act(() => app.current.undo());
    expect(app.current.node().params.p1).toBe(3);
  });

  it('adds no step in the history itself, for a node with and without other ui', () => {
    const documents = new WorkflowDocuments();
    const start = graph('wf', 'Loaded', ['a', 'b']);
    const history = documents.historyFor({}, 'wf', start);
    const none = () => undefined;
    const withNodes = (nodes: WorkflowNode[]) => { history.queue({ nodes }, none); history.push(none); };
    const moved = start.nodes.map(node => node.id === 'a' ? { ...node, position: [5, 5] as [number, number], ui: { title: 'A' } } : node);
    withNodes(moved);
    for (let click = 0; click < 50; click += 1) {
      const open = click % 2 === 0;
      withNodes(moved.map(node => ({ ...node, ui: open ? { ...node.ui, paramsExpanded: 'more' as const } : { ...node.ui } })));
    }
    expect(history.move(-1, none)!.nodes).toEqual(start.nodes);
    expect(history.move(-1, none)).toBeNull();
    // An edit of the ui that is one (a title) is still a step.
    expect(history.move(1, none)!.nodes.find(node => node.id === 'a')!.ui).toMatchObject({ title: 'A' });
  });
});
