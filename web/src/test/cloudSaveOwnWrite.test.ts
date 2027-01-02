import { act, renderHook, waitFor } from '@testing-library/react';
import { Provider, createStore } from 'jotai';
import { createElement, useEffect, useRef, type ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as Y from 'yjs';
import type { Workflow } from '../types';

const website = vi.hoisted(() => ({
  createCloudWorkflow: vi.fn(), getCloudWorkflow: vi.fn(), listCloudWorkflows: vi.fn(), saveCloudWorkflow: vi.fn(),
  submitCloudRun: vi.fn(),
}));
vi.mock('../api/website', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/website')>()), ...website,
}));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));

import { submitCloudRun, type CloudRunHost } from '../api/runs';
import type { WorkflowRow } from '@bionodulo/contract';
import { CloudRunSubmissionError, rowToWorkflow, WebsiteApiError, workflowDefinition } from '../api/website';
import { CloudSaveQueue, storedContentId, type CloudSaveHost } from '../features/workflow/cloudSaveQueue';
import '../features/workflow/newest';
import { RoomSync, rowBase } from '../collab/roomSync';
import { roomContentId, workflowToDoc, writeRoomStamp } from '../collab/yjsDoc';
import { WorkflowDocuments, workflowDocuments } from '../features/workflow/documents';
import { normalizeWorkflow, workflowSaveKey, type OpenWorkflow } from '../features/workflow/openWorkflow';
import { followSaved } from '../features/workflow/followSaved';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import type { WorkbenchHost } from '../mcp/hostUtils';
import { McpCloudRuntime } from '../mcp/cloudRuntime';
import { installMcpRuntime } from '../mcp/runtime';
import { cloudConfigAtom } from '../state/appAtoms';
import { dismissAllNotifications, dismissNotification, getNotificationsSnapshot } from '../state/notifications';
import { writeOpenWorkflows } from '../state/openWorkflows';
import { redactSecrets } from '../utils/redaction';
import { roomHost } from './helpers/roomHost';

const CONTEXT = { expectedUserId: 'user-a', expectedTeamId: 'team-a' };
const START = '2026-11-19T10:00:00.000Z';

function workflow(id: string, name = id): OpenWorkflow {
  return normalizeWorkflow({
    id, version: '2.0', app: 'bionodulo', name, description: '',
    nodes: [{ id: 'align', type: 'bwa_mem', position: [10, 20], params: { preset: 'short reads', threads: 4 } }],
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

/**
 * The website's workflow row as far as saving and running use it: a PUT that
 * names a revision is refused with 409 once the row has moved on, every
 * accepted PUT moves the revision whatever it writes, the name is trimmed and
 * the definition comes back with its keys reordered. A run that names a
 * revision is refused with 409 unless the row is at it. A workflow created
 * from a definition is a row of its own, the same one for a replayed key.
 */
function fakeWebsite(initial: OpenWorkflow) {
  let clock = Date.parse(START);
  const tick = () => new Date(clock += 1000).toISOString();
  const stored = (wf: Workflow, updatedAt: string, id = initial.id): WorkflowRow => ({
    id, name: (wf.name || 'Untitled').trim(), description: wf.description?.trim() || null,
    definition: asStored(JSON.parse(JSON.stringify(workflowDefinition(wf)))) as WorkflowRow['definition'], updatedAt,
  });
  let row = stored(initial, START);
  const created = new Map<string, WorkflowRow>();
  const puts: Array<{ status: number | 'lost' | 'unreachable'; name: string; expected?: string }> = [];
  const runs: Array<{ status: number; expected?: string }> = [];
  let answerLost = false;
  let unreachable = false;
  let held: Promise<void> | null = null;

  website.listCloudWorkflows.mockImplementation(async () => [{ id: row.id, name: row.name, description: row.description }]);
  website.getCloudWorkflow.mockImplementation(async (id: string = row.id) => {
    const found = id === row.id ? row : [...created.values()].find(copy => copy.id === id);
    if (!found) throw new WebsiteApiError('Workflow not found', 404);
    return rowToWorkflow(structuredClone(found));
  });
  website.createCloudWorkflow.mockImplementation(async (name: string, options: { clientRequestId: string; workflow: Workflow }) => {
    if (!created.has(options.clientRequestId)) {
      created.set(options.clientRequestId, stored({ ...options.workflow, name }, tick(), `copy-${created.size + 1}`));
    }
    return rowToWorkflow(structuredClone(created.get(options.clientRequestId)!));
  });
  website.saveCloudWorkflow.mockImplementation(async (wf: Workflow, context?: Scope) => {
    const put = { name: wf.name, expected: context?.expectedUpdatedAt };
    if (unreachable) {
      puts.push({ ...put, status: 'unreachable' });
      throw new TypeError('Failed to fetch');
    }
    if (context?.expectedUpdatedAt !== undefined && Date.parse(context.expectedUpdatedAt) !== Date.parse(row.updatedAt!)) {
      puts.push({ ...put, status: 409 });
      throw new WebsiteApiError('Workflow changed since it was opened.', 409);
    }
    row = stored(wf, tick());
    if (held) {
      const release = held;
      held = null;
      await release;
    }
    if (answerLost) {
      answerLost = false;
      puts.push({ ...put, status: 'lost' });
      throw new TypeError('Failed to fetch');
    }
    puts.push({ ...put, status: 200 });
    return structuredClone(row);
  });
  website.submitCloudRun.mockImplementation(async (
    id: string, _compute: unknown, _inputs: unknown, _parameters: unknown, expected?: string,
  ) => {
    if (expected !== undefined && Date.parse(expected) !== Date.parse(row.updatedAt!)) {
      runs.push({ status: 409, expected });
      throw new CloudRunSubmissionError('Workflow changed after run review.', false, id, 409);
    }
    runs.push({ status: 200, expected });
    return { runId: `run-${runs.length}` };
  });

  return {
    puts, runs,
    row: () => row,
    created: () => [...created.values()],
    revision: () => row.updatedAt!,
    /** The next accepted save is stored, but its answer never arrives. */
    loseNextAnswer() { answerLost = true; },
    /** The next accepted save is stored at once, and answered only when the returned function is called. */
    holdNextAnswer() {
      let release!: () => void;
      held = new Promise(resolve => { release = resolve; });
      return release;
    },
    /** Requests do not reach the website at all. */
    setUnreachable(value: boolean) { unreachable = value; },
    /** Someone else saves the row from another editor. */
    saveElsewhere(wf: Workflow) { row = stored(wf, tick()); },
  };
}

function editor(documents = new WorkflowDocuments()) {
  const host: CloudSaveHost = { documents, isMounted: () => true, currentScope: () => 'user-a.team-a', setRequestId: vi.fn(), onCreated: vi.fn() };
  const queue = new CloudSaveQueue('user-a.team-a', CONTEXT, host);
  /** What the editor hands a run: the row it saved to and the revision it holds it at. */
  const runHost: CloudRunHost = {
    ensureOwner: () => undefined,
    persist: async wf => {
      await queue.saveNow(wf as OpenWorkflow);
      return { id: wf.id!, revision: queue.revision(wf.id!) };
    },
    currentRevision: wf => queue.revisionForRun(wf as OpenWorkflow),
  };
  return { documents, queue, host, run: (wf: OpenWorkflow) => submitCloudRun(wf, undefined, runHost) };
}

async function settle(milliseconds = 0) {
  await vi.advanceTimersByTimeAsync(milliseconds);
}

/** The cloud editor's account, user-a in team-a, for the hooks rendered under it. */
function signedIn() {
  const store = createStore();
  store.set(cloudConfigAtom, {
    editorMode: true,
    user: { id: 'user-a', name: 'A', email: 'a@example.test' }, team: { id: 'team-a', name: 'A' },
    accountUrl: null, clerkPublishableKey: null, oauth: null,
  });
  return ({ children }: { children: ReactNode }) => createElement(Provider, { store }, children);
}

function cloudEditor() {
  return renderHook(() => useWorkflow(), { wrapper: signedIn() });
}

const notice = (id: string) => getNotificationsSnapshot().find(notification => notification.id === `cloud-save-${id}`);

/**
 * An MCP host in front of the fake website: the server's get_workflow answers the row with its secrets masked, as the
 * website's MCP server does, and the app-only cloud_editor_request answers it as stored.
 */
function mcpHost(site: ReturnType<typeof fakeWebsite>, calls: string[] = []): WorkbenchHost {
  return {
    connect: async () => undefined, onOpen: () => () => undefined, message: async () => undefined,
    context: async () => undefined, openLink: async () => undefined,
    tool: (async (name: string, args: Record<string, unknown> = {}) => {
      calls.push(name);
      const row = structuredClone(site.row());
      if (name === 'get_workflow') return { ...row, definition: redactSecrets(row.definition) };
      if (name === 'cloud_editor_request' && args.surface === 'website' && args.method === 'GET'
        && args.path === `/api/workflows/${row.id}`) {
        return { status: 200, body: { success: true, data: row }, content_type: 'application/json' };
      }
      if (args.path === `/api/workflows/${row.id}/pulse`) {
        return { status: 200, body: { success: true, data: { updatedAt: row.updatedAt, lastRunAt: null } }, content_type: 'application/json' };
      }
      throw new Error(`Unexpected tool ${name}`);
    }) as WorkbenchHost['tool'],
  };
}

/** The workflow with a secret in a node's parameters. */
function withSecret(wf: OpenWorkflow, name: string, apiKey: string): OpenWorkflow {
  return { ...wf, name, nodes: wf.nodes.map(item => ({ ...item, params: { ...item.params, api_key: apiKey } })) };
}

describe('a cloud save conflicts only with a write that is not the tab\'s own', () => {
  const loaded = workflow('wf', 'Loaded');
  let site: ReturnType<typeof fakeWebsite>;

  beforeEach(() => {
    vi.useFakeTimers();
    vi.resetAllMocks();
    site = fakeWebsite(loaded);
  });
  afterEach(() => vi.useRealTimers());

  it('tells content apart whatever the store did to its key order, name and description', () => {
    const sent = { ...loaded, name: '  Mine ', description: ' note ' };
    const readBack = rowToWorkflow({
      id: 'wf', name: 'Mine', description: 'note', updatedAt: START,
      definition: asStored(JSON.parse(JSON.stringify(workflowDefinition(sent)))) as WorkflowRow['definition'],
    });
    expect(workflowSaveKey(readBack)).not.toBe(workflowSaveKey(sent));
    expect(storedContentId(workflowSaveKey(readBack))).toBe(storedContentId(workflowSaveKey(sent)));
    const other = { ...sent, nodes: [{ ...sent.nodes[0], params: { preset: 'short reads', threads: 8 } }] };
    expect(storedContentId(workflowSaveKey(other))).not.toBe(storedContentId(workflowSaveKey(sent)));
    // A workflow without a version reads back with the default one.
    const { version: _version, ...unversioned } = loaded;
    const bare = unversioned as OpenWorkflow;
    const bareRead = rowToWorkflow({ id: 'wf', name: bare.name, description: null,
      definition: JSON.parse(JSON.stringify(workflowDefinition(bare))) as WorkflowRow['definition'] });
    expect(storedContentId(workflowSaveKey(bareRead))).toBe(storedContentId(workflowSaveKey(bare)));
  });

  it('reads a row back in the store\'s key order as the content the tab saved, with nothing to write', () => {
    const { queue } = editor();
    queue.trackServerRow(loaded, START);
    const readBack = rowToWorkflow({
      id: 'wf', name: loaded.name, description: loaded.description || null, updatedAt: START,
      definition: asStored(JSON.parse(JSON.stringify(workflowDefinition(loaded)))) as WorkflowRow['definition'],
    });
    expect(JSON.stringify(workflowDefinition(readBack))).not.toBe(JSON.stringify(workflowDefinition(loaded)));
    expect(workflowSaveKey(readBack)).toBe(workflowSaveKey(loaded));
    expect(queue.isDirty(normalizeWorkflow(readBack))).toBe(false);
  });

  it('ends saved after a retry of a save that was stored but whose answer was lost', async () => {
    const { queue, documents } = editor();
    queue.trackServerRow(loaded, START);
    site.loseNextAnswer();
    const edited = { ...loaded, name: 'Edit 1' };
    queue.sync([edited], true);
    await settle(1200);
    expect(queue.getStates().wf).toEqual({ key: workflowSaveKey(edited), phase: 'error' });
    expect(documents.updatedAt('wf')).toBe(START);
    expect(site.row().name).toBe('Edit 1');

    queue.retry(edited);
    await settle();
    expect(documents.isConflicted('wf')).toBe(false);
    expect(queue.getStates()).toEqual({});
    expect(documents.baseline('wf')).toEqual({ savedKey: workflowSaveKey(edited), updatedAt: site.revision(), conflict: false });
    // The retry was refused for its revision, and the row turned out to hold it already.
    expect(site.puts.map(put => put.status)).toEqual(['lost', 409]);

    // The next edit names the revision the lost save produced.
    queue.sync([{ ...edited, name: 'Edit 2' }], true);
    await settle(1200);
    expect(site.puts.at(-1)).toMatchObject({ status: 200, name: 'Edit 2' });
    expect(queue.getStates()).toEqual({});
  });

  it('saves a further edit over its own lost save instead of raising a conflict', async () => {
    const { queue, documents } = editor();
    queue.trackServerRow(loaded, START);
    site.loseNextAnswer();
    queue.sync([{ ...loaded, name: 'Edit 1' }], true);
    await settle(1200);
    const lostRevision = site.revision();

    const second = { ...loaded, name: 'Edit 2' };
    queue.sync([second], true);
    await settle(1200);
    expect(site.puts).toEqual([
      { status: 'lost', name: 'Edit 1', expected: START },
      { status: 409, name: 'Edit 2', expected: START },
      { status: 200, name: 'Edit 2', expected: lostRevision },
    ]);
    expect(site.row().name).toBe('Edit 2');
    expect(documents.isConflicted('wf')).toBe(false);
    expect(queue.getStates()).toEqual({});
    expect(documents.baseline('wf')).toEqual({ savedKey: workflowSaveKey(second), updatedAt: site.revision(), conflict: false });
  });

  it('recognises its lost save behind edits that never reached the website', async () => {
    const { queue, documents } = editor();
    queue.trackServerRow(loaded, START);
    site.loseNextAnswer();
    queue.sync([{ ...loaded, name: 'Edit 1' }], true);
    await settle(1200);
    site.setUnreachable(true);
    queue.sync([{ ...loaded, name: 'Edit 2' }], true);
    await settle(1200);
    site.setUnreachable(false);
    const third = { ...loaded, name: 'Edit 3' };
    queue.sync([third], true);
    await settle(1200);
    expect(site.puts.map(put => put.status)).toEqual(['lost', 'unreachable', 409, 200]);
    expect(site.row().name).toBe('Edit 3');
    expect(documents.isConflicted('wf')).toBe(false);
    expect(queue.getStates()).toEqual({});
  });

  it('recognises a save that was on its way when the account changed, once that account is back', async () => {
    const first = editor();
    first.queue.trackServerRow(loaded, START);
    const answer = site.holdNextAnswer();
    const edited = { ...loaded, name: 'Edit 1' };
    first.queue.sync([edited], true);
    await settle(1200);
    expect(site.row().name).toBe('Edit 1');
    // Retired with the request out: its answer changes nothing any more.
    const parked = first.queue.park();
    answer();
    await settle();
    expect(first.documents.updatedAt('wf')).toBe(START);

    const next = editor();
    next.queue.restore(parked, [edited]);
    expect(next.queue.getStates().wf).toMatchObject({ phase: 'error' });
    expect(next.documents.updatedAt('wf')).toBe(START);
    next.queue.retry(edited);
    await settle();
    expect(next.documents.isConflicted('wf')).toBe(false);
    expect(next.queue.getStates()).toEqual({});
    expect(next.documents.updatedAt('wf')).toBe(site.revision());
  });

  it('goes on from a row that someone wrote again without changing it', async () => {
    const { queue, documents } = editor();
    queue.trackServerRow(loaded, START);
    // An older editor build stores the workflow again on every Run.
    site.saveElsewhere(loaded);
    const moved = site.revision();
    const edited = { ...loaded, name: 'Mine' };
    queue.sync([edited], true);
    await settle(1200);
    expect(site.puts).toEqual([
      { status: 409, name: 'Mine', expected: START },
      { status: 200, name: 'Mine', expected: moved },
    ]);
    expect(documents.isConflicted('wf')).toBe(false);
    expect(queue.getStates()).toEqual({});
  });

  it('still raises a conflict for content someone else wrote, also after a lost save of its own', async () => {
    const { queue, documents } = editor();
    queue.trackServerRow(loaded, START);
    site.loseNextAnswer();
    queue.sync([{ ...loaded, name: 'Edit 1' }], true);
    await settle(1200);
    site.saveElsewhere({ ...loaded, name: 'Theirs' });

    const second = { ...loaded, name: 'Edit 2' };
    queue.sync([second], true);
    await settle(1200);
    expect(documents.isConflicted('wf')).toBe(true);
    expect(queue.getStates().wf).toEqual({ key: workflowSaveKey(second), phase: 'error', conflict: true });
    expect(site.row().name).toBe('Theirs');
    expect(site.puts.map(put => put.status)).toEqual(['lost', 409]);
  });

  it('keeps a tab in conflict marked unsaved when its content goes back to what was saved', async () => {
    const { queue, documents } = editor();
    queue.trackServerRow(loaded, START);
    site.saveElsewhere({ ...loaded, name: 'Theirs' });
    queue.sync([{ ...loaded, name: 'Mine' }], true);
    await settle(1200);
    expect(documents.isConflicted('wf')).toBe(true);

    queue.sync([loaded], true);
    await settle(5000);
    expect(queue.getStates().wf).toEqual({ key: workflowSaveKey(loaded), phase: 'error', conflict: true });
    expect(documents.saveStatus('wf')).toBe('conflict');
    expect(site.puts).toHaveLength(1);
  });
});

describe('a run does not write a workflow that has no unsaved change', () => {
  const loaded = workflow('wf', 'Loaded');
  let site: ReturnType<typeof fakeWebsite>;

  beforeEach(() => {
    vi.useFakeTimers();
    vi.resetAllMocks();
    site = fakeWebsite(loaded);
  });
  afterEach(() => vi.useRealTimers());

  it('sends nothing for a clean tab, waits for a save on its way, and saves what differs', async () => {
    const { queue } = editor();
    queue.trackServerRow(loaded, START);
    // Not even for a moment does the tab count as unsaved.
    const stateChanged = vi.fn();
    const unsubscribe = queue.subscribe(stateChanged);
    await queue.saveNow(loaded);
    unsubscribe();
    expect(site.puts).toEqual([]);
    expect(stateChanged).not.toHaveBeenCalled();
    expect(queue.getStates()).toEqual({});

    // A save of the same content is on its way: the run waits for it and adds no second one.
    const answer = site.holdNextAnswer();
    const edited = { ...loaded, name: 'Edited' };
    queue.sync([edited], true);
    await settle(1200);
    const saved = vi.fn();
    void queue.saveNow(edited).then(saved);
    await settle();
    expect(saved).not.toHaveBeenCalled();
    answer();
    await settle();
    expect(saved).toHaveBeenCalledOnce();
    expect(site.puts.map(put => put.status)).toEqual([200]);
    expect(queue.getStates()).toEqual({});

    await queue.saveNow({ ...edited, name: 'Edited again' });
    expect(site.puts.map(put => put.name)).toEqual(['Edited', 'Edited again']);
  });

  it('lets two editors of one unedited workflow both run, and leaves neither in conflict', async () => {
    const a = editor();
    const b = editor();
    a.queue.trackServerRow(loaded, START);
    b.queue.trackServerRow(loaded, START);

    await a.run(loaded);
    await a.run(loaded);
    await b.run(loaded);
    expect(site.puts).toEqual([]);
    expect(site.runs).toEqual([
      { status: 200, expected: START }, { status: 200, expected: START }, { status: 200, expected: START },
    ]);
    expect(site.revision()).toBe(START);
    expect(a.documents.isConflicted('wf')).toBe(false);
    expect(b.documents.isConflicted('wf')).toBe(false);
    expect(b.queue.getStates()).toEqual({});
  });

  it('runs from a tab whose row was only written again, against the row\'s revision', async () => {
    const { queue, documents, run } = editor();
    queue.trackServerRow(loaded, START);
    site.saveElsewhere(loaded);

    const record = await run(loaded);
    expect(record.run_id).toBe('run-2');
    expect(site.runs).toEqual([{ status: 409, expected: START }, { status: 200, expected: site.revision() }]);
    expect(site.puts).toEqual([]);
    expect(documents.isConflicted('wf')).toBe(false);
    expect(documents.updatedAt('wf')).toBe(site.revision());
    expect(queue.getStates()).toEqual({});
  });

  it('does not submit a run again whose refusal was not about the row, as when it was cancelled while its inputs were copied', async () => {
    const { queue, documents, run } = editor();
    queue.trackServerRow(loaded, START);
    website.submitCloudRun.mockRejectedValue(
      new CloudRunSubmissionError('The run ended before its worker was dispatched.', false, 'wf', 409),
    );

    await expect(run(loaded)).rejects.toThrow('The run ended before its worker was dispatched.');
    expect(website.submitCloudRun).toHaveBeenCalledOnce();
    expect(documents.isConflicted('wf')).toBe(false);
    expect(queue.getStates()).toEqual({});
  });

  it('inside an MCP host, marks that second submission as part of the attempt the person reviewed', async () => {
    const runtime = { allowResubmission: vi.fn() };
    installMcpRuntime(runtime as unknown as McpCloudRuntime);
    try {
      const { queue, run } = editor();
      queue.trackServerRow(loaded, START);
      site.saveElsewhere(loaded);

      await run(loaded);
      expect(runtime.allowResubmission).toHaveBeenCalledExactlyOnceWith('wf');
      expect(site.runs.map(entry => entry.status)).toEqual([409, 200]);
    } finally {
      installMcpRuntime(undefined);
    }
  });

  it('refuses a run from a tab that does not hold what the row holds now, and puts the tab in conflict', async () => {
    const { queue, documents, run } = editor();
    queue.trackServerRow(loaded, START);
    site.saveElsewhere({ ...loaded, name: 'Theirs' });

    await expect(run(loaded)).rejects.toThrow('This workflow was changed elsewhere');
    expect(site.runs).toEqual([{ status: 409, expected: START }]);
    expect(site.puts).toEqual([]);
    expect(documents.isConflicted('wf')).toBe(true);
    expect(queue.getStates().wf).toEqual({ key: workflowSaveKey(loaded), phase: 'error', conflict: true });

    // Once the tab has loaded that revision the run goes ahead.
    const latest = normalizeWorkflow(await website.getCloudWorkflow('wf'));
    queue.adopt(latest, site.revision());
    await run(latest);
    expect(site.runs.at(-1)).toEqual({ status: 200, expected: site.revision() });
  });

  it('leaves the refusal standing, without a conflict, when the tab itself saved something else meanwhile', async () => {
    const { queue, documents, run } = editor();
    queue.trackServerRow(loaded, START);
    // The run is on its way when an edit made after pressing Run is saved.
    const submit = website.submitCloudRun.getMockImplementation()!;
    website.submitCloudRun.mockImplementationOnce(async (...args: Parameters<typeof submit>) => {
      await queue.saveNow({ ...loaded, name: 'Edited after pressing Run' });
      return submit(...args);
    });

    await expect(run(loaded)).rejects.toThrow('Workflow changed after run review.');
    expect(site.runs).toEqual([{ status: 409, expected: START }]);
    expect(site.row().name).toBe('Edited after pressing Run');
    expect(documents.isConflicted('wf')).toBe(false);
    expect(queue.getStates()).toEqual({});
  });

  it('does not run from a tab in conflict', async () => {
    const { queue, run } = editor();
    queue.trackServerRow(loaded, START);
    queue.markConflict(loaded);
    await expect(run(loaded)).rejects.toThrow();
    expect(site.runs).toEqual([]);
    expect(site.puts).toEqual([]);
  });
});

describe('a save while the workflow is shared live', () => {
  const loaded = workflow('wf', 'Loaded');
  let site: ReturnType<typeof fakeWebsite>;

  beforeEach(() => {
    vi.useFakeTimers();
    vi.resetAllMocks();
    site = fakeWebsite(loaded);
  });
  afterEach(() => vi.useRealTimers());

  it('keeps a conflict that is showing and holds the tab\'s saves back', async () => {
    const { queue, documents } = editor();
    queue.trackServerRow(loaded, START);
    site.saveElsewhere({ ...loaded, name: 'Theirs' });
    queue.sync([{ ...loaded, name: 'Mine' }], true);
    await settle(1200);
    expect(documents.isConflicted('wf')).toBe(true);

    queue.setShared('wf');
    expect(documents.baseline('wf')).toMatchObject({ updatedAt: START, conflict: true });
    queue.sync([{ ...loaded, name: 'Mine, one more key' }], true);
    await settle(5000);
    expect(site.puts).toHaveLength(1);
    expect(site.row().name).toBe('Theirs');
    expect(queue.getStates().wf).toMatchObject({ phase: 'error', conflict: true });
  });

  it('names the revision, and goes on from the row after a save by someone in the room', async () => {
    const { queue, documents } = editor();
    queue.trackServerRow(loaded, START);
    queue.setShared('wf');
    const merged = { ...loaded, name: 'Merged' };
    queue.sync([merged], true);
    await settle(1200);
    expect(site.puts).toEqual([{ status: 200, name: 'Merged', expected: START }]);
    expect(documents.updatedAt('wf')).toBe(site.revision());

    // The other participant saves the merged content, as their editor holds it.
    site.saveElsewhere({ ...merged, nodes: [...merged.nodes].reverse(), name: 'Merged by them' });
    const theirs = site.revision();
    // Their bound tab stamps the room with that save, and this tab sees the stamp.
    documents.noteRoomStamp('wf', theirs);
    const more = { ...merged, name: 'Merged more' };
    queue.sync([more], true);
    await settle(1200);
    expect(site.puts.slice(1)).toEqual([
      { status: 409, name: 'Merged more', expected: expect.any(String) },
      { status: 200, name: 'Merged more', expected: theirs },
    ]);
    expect(website.getCloudWorkflow).toHaveBeenCalledTimes(1);
    expect(documents.isConflicted('wf')).toBe(false);
    expect(queue.getStates()).toEqual({});
  });

  it('gives up as a failed save, not a conflict, when the room keeps saving ahead of it', async () => {
    const { queue, documents } = editor();
    queue.trackServerRow(loaded, START);
    queue.setShared('wf');
    website.saveCloudWorkflow.mockRejectedValue(new WebsiteApiError('Workflow changed since it was opened.', 409));
    let reads = 0;
    // Each of those saves is the room's: its stamp is there by the time the row is read.
    website.getCloudWorkflow.mockImplementation(async () => {
      const updatedAt = new Date(Date.parse(START) + (reads += 1) * 1000).toISOString();
      documents.noteRoomStamp('wf', updatedAt);
      return rowToWorkflow({ ...structuredClone(site.row()), name: 'Theirs', updatedAt });
    });
    const mine = { ...loaded, name: 'Mine' };
    queue.sync([mine], true);
    await settle(1200);
    expect(website.saveCloudWorkflow).toHaveBeenCalledTimes(4);
    expect(documents.isConflicted('wf')).toBe(false);
    expect(queue.getStates().wf).toEqual({ key: workflowSaveKey(mine), phase: 'error' });
  });

  it('detects a writer outside the room while nobody else is in it', async () => {
    const { queue, documents } = editor();
    queue.trackServerRow(loaded, START);
    // Collaboration is on for this tab, but it is alone in its room: not shared.
    queue.setShared(null);
    site.saveElsewhere({ ...loaded, name: 'From another browser tab' });
    queue.sync([{ ...loaded, name: 'Mine (stale tab)' }], true);
    await settle(1200);
    expect(site.puts).toEqual([{ status: 409, name: 'Mine (stale tab)', expected: START }]);
    expect(site.row().name).toBe('From another browser tab');
    expect(documents.isConflicted('wf')).toBe(true);
  });

  it('checks the first save after the session against what the room left in the row', async () => {
    const { queue, documents } = editor();
    queue.trackServerRow(loaded, START);
    queue.setShared('wf');
    const merged = { ...loaded, name: 'Merged' };
    queue.sync([merged], true);
    await settle(1200);
    const own = site.revision();
    // The other participant saves last, then the session ends.
    site.saveElsewhere({ ...merged, name: 'Merged by them' });
    const left = site.revision();
    documents.noteRoomStamp('wf', left);
    queue.setShared(null);
    await settle();
    expect(website.getCloudWorkflow).toHaveBeenCalledTimes(1);
    // The row holds their form of the content, not the tab's: the tab is not moved to that revision.
    expect(documents.updatedAt('wf')).toBe(own);
    expect(documents.isRoomFed('wf')).toBe(false);

    // A save by someone who was in the room is not a conflict: the next save replaces it, naming the revision it left.
    const alone = { ...merged, name: 'Alone again' };
    queue.sync([alone], true);
    await settle(1200);
    expect(site.puts.at(-1)).toEqual({ status: 200, name: 'Alone again', expected: left });
    expect(documents.isConflicted('wf')).toBe(false);
    expect(queue.getStates()).toEqual({});

    // A row the room only wrote again hands the tab its revision when the room is left.
    queue.setShared('wf');
    site.saveElsewhere(alone);
    queue.setShared(null);
    await settle();
    expect(documents.updatedAt('wf')).toBe(site.revision());

    // A later change from anywhere else is.
    site.saveElsewhere({ ...merged, name: 'From outside, after the session' });
    queue.sync([{ ...alone, name: 'Mine after the session' }], true);
    await settle(1200);
    expect(site.puts.at(-1)).toMatchObject({ status: 409, name: 'Mine after the session' });
    expect(site.row().name).toBe('From outside, after the session');
    expect(documents.isConflicted('wf')).toBe(true);
  });

  it('settles a refusal as a room save for a tab that took content from its room, until its revision is confirmed', async () => {
    const { queue, documents } = editor();
    queue.trackServerRow(loaded, START);
    // The tab came back to a room others had gone on editing and saving, and are gone from.
    documents.noteRoomContent('wf');
    site.saveElsewhere({ ...loaded, name: 'Saved by the room meanwhile' });
    // The room's stamp, read when the tab was bound to it, names that save.
    documents.noteRoomStamp('wf', site.revision());
    const synced = { ...loaded, name: 'Synced from the room' };
    queue.sync([synced], true);
    await settle(1200);
    expect(site.puts.map(put => put.status)).toEqual([409, 200]);
    expect(documents.isConflicted('wf')).toBe(false);
    expect(documents.isRoomFed('wf')).toBe(false);

    // From its confirmed revision on, a write from elsewhere is a conflict again.
    site.saveElsewhere({ ...loaded, name: 'From outside' });
    queue.sync([{ ...synced, name: 'Mine' }], true);
    await settle(1200);
    expect(documents.isConflicted('wf')).toBe(true);
  });
});

describe('a newer revision seen inside an MCP host', () => {
  const loaded = workflow('wf', 'Loaded');
  let site: ReturnType<typeof fakeWebsite>;
  let runtime: McpCloudRuntime;
  let calls: string[];

  beforeEach(() => {
    vi.useFakeTimers();
    vi.resetAllMocks();
    site = fakeWebsite(loaded);
    calls = [];
    runtime = new McpCloudRuntime(mcpHost(site, calls));
    runtime.teamId = 'team-a';
    installMcpRuntime(runtime);
    workflowDocuments.reset();
  });
  afterEach(() => {
    installMcpRuntime(undefined);
    vi.useRealTimers();
  });

  function followed(queue: CloudSaveQueue, open: OpenWorkflow) {
    const adopt = vi.fn((row: Workflow, revision?: string) => queue.adopt(row as OpenWorkflow, revision));
    return { adopt, stop: followSaved({ id: 'wf', queue, adopt, tab: () => open, readRuns: async () => true }) };
  }

  it('is not a conflict when the row holds the tab\'s own save whose answer was lost', async () => {
    const { queue, documents } = editor(workflowDocuments);
    queue.trackServerRow(loaded, START);
    site.loseNextAnswer();
    const edited = { ...loaded, name: 'Edit 1' };
    queue.sync([edited], true);
    await settle(1200);
    expect(queue.getStates().wf).toEqual({ key: workflowSaveKey(edited), phase: 'error' });
    const lostRevision = site.revision();

    const { adopt, stop } = followed(queue, edited);
    await settle(8000);
    // The tab is saved, and no longer says that it is not.
    expect(queue.getStates()).toEqual({});
    expect(documents.isConflicted('wf')).toBe(false);
    expect(adopt).not.toHaveBeenCalled();
    // The tab goes on from the revision the lost save produced, which holds what the tab holds.
    expect(documents.updatedAt('wf')).toBe(lostRevision);
    expect(queue.isDirty(edited)).toBe(false);

    // So a retry has nothing to write.
    queue.retry(edited);
    await settle();
    expect(site.puts.map(put => put.status)).toEqual(['lost']);
    expect(queue.getStates()).toEqual({});
    stop();
  });

  it('is a conflict when the row holds what someone else saved', async () => {
    const { queue, documents } = editor(workflowDocuments);
    queue.trackServerRow(loaded, START);
    site.setUnreachable(true);
    const mine = { ...loaded, name: 'Mine' };
    queue.sync([mine], true);
    await settle(1200);
    site.saveElsewhere({ ...loaded, name: 'Theirs' });

    const { adopt, stop } = followed(queue, mine);
    await settle(8000);
    expect(documents.isConflicted('wf')).toBe(true);
    expect(queue.getStates().wf).toEqual({ key: workflowSaveKey(mine), phase: 'error', conflict: true });
    expect(adopt).not.toHaveBeenCalled();
    expect(documents.updatedAt('wf')).toBe(START);
    stop();
  });

  it('takes the newer row as stored, never with the masks of the host get_workflow', async () => {
    const { queue } = editor(workflowDocuments);
    const open = withSecret(loaded, 'Loaded', 'real-key-1');
    site.saveElsewhere(open);
    const first = site.revision();
    queue.trackServerRow(open, first);
    // The host's model saves a change (update_workflow keeps the stored key), and the clean tab takes it.
    site.saveElsewhere(withSecret(loaded, 'Renamed by the host', 'real-key-1'));
    const { adopt, stop } = followed(queue, open);
    await settle(8000);
    expect(adopt).toHaveBeenCalledTimes(1);
    const [taken, revision] = adopt.mock.calls[0] as [OpenWorkflow, string];
    expect(taken.name).toBe('Renamed by the host');
    expect(taken.nodes[0].params).toMatchObject({ api_key: 'real-key-1' });
    expect(JSON.stringify(taken)).not.toContain('***');
    expect(revision).toBe(site.revision());
    expect(calls).not.toContain('get_workflow');
    stop();
  });

  it('lends a paid run\'s review the revision the tab is at, while the editor is open', async () => {
    const lent = vi.spyOn(runtime, 'readTabRevisions');
    const { result, unmount } = cloudEditor();
    const reader = lent.mock.calls[0][0];
    const { queue } = result.current.cloudRows!;
    queue.trackServerRow(loaded, START);
    expect(reader('wf')).toBe(START);
    queue.adopt(loaded, '2026-11-19T11:00:00.000Z');
    expect(reader('wf')).toBe('2026-11-19T11:00:00.000Z');
    unmount();
  });

  it('reads the row without moving the revision the poll compares with', async () => {
    const { queue, documents } = editor();
    queue.trackServerRow(loaded, START);
    site.saveElsewhere({ ...loaded, name: 'Theirs' });
    const row = await runtime.readWorkflow('wf');
    expect(row).toMatchObject({ id: 'wf', name: 'Theirs', updatedAt: site.revision() });
    expect(documents.updatedAt('wf')).toBe(START);
  });
});

describe('a tab that returns to the content of a save on its way', () => {
  const loaded = workflow('wf', 'Loaded');

  beforeEach(() => {
    vi.useFakeTimers();
    vi.resetAllMocks();
  });
  afterEach(() => vi.useRealTimers());

  function slowSave() {
    let finish!: (row: { updatedAt: string }) => void;
    let fail!: (error: unknown) => void;
    website.saveCloudWorkflow.mockReturnValueOnce(new Promise((resolve, reject) => { finish = resolve; fail = reject; }));
    return { finish, fail: (error: unknown) => fail(error) };
  }

  it('is clean when that save is confirmed', async () => {
    const { queue, documents } = editor();
    queue.trackServerRow(loaded, START);
    const save = slowSave();
    const b = { ...loaded, name: 'B' };
    queue.sync([b], true);
    await settle(1200);
    queue.sync([{ ...loaded, name: 'C' }], true);
    queue.sync([b], true);
    expect(queue.getStates().wf).toMatchObject({ phase: 'pending' });

    save.finish({ updatedAt: '2026-11-19T10:05:00.000Z' });
    await settle(5000);
    expect(documents.savedKey('wf')).toBe(workflowSaveKey(b));
    expect(queue.getStates()).toEqual({});
    expect(documents.saveStatus('wf')).toBe('saved');
    expect(website.saveCloudWorkflow).toHaveBeenCalledTimes(1);
  });

  it('is a failed save when that save fails', async () => {
    const { queue } = editor();
    queue.trackServerRow(loaded, START);
    const save = slowSave();
    const b = { ...loaded, name: 'B' };
    queue.sync([b], true);
    await settle(1200);
    queue.sync([{ ...loaded, name: 'C' }], true);
    queue.sync([b], true);

    save.fail(new WebsiteApiError('offline', 503));
    await settle(5000);
    expect(queue.getStates().wf).toEqual({ key: workflowSaveKey(b), phase: 'error' });
    expect(website.saveCloudWorkflow).toHaveBeenCalledTimes(1);
  });
});

describe('the ways out of a conflict, in the editor', () => {
  const loaded = workflow('wf', 'Loaded');
  let site: ReturnType<typeof fakeWebsite>;

  const press = async (id: string, label: string) => {
    const action = notice(id)!.actions.find(candidate => candidate.label === label)!;
    await act(async () => { action.onClick(`cloud-save-${id}`); });
  };

  async function inConflict() {
    const hook = cloudEditor();
    await waitFor(() => expect(hook.result.current.activeWorkflow.name).toBe('Loaded'));
    site.saveElsewhere({ ...loaded, name: 'Theirs' });
    act(() => hook.result.current.updateWorkflow(0, { name: 'Mine', description: 'my notes' }));
    await waitFor(() => expect(notice('wf')).toMatchObject({ title: 'Someone else changed this workflow' }), { timeout: 4000 });
    return hook;
  }

  beforeEach(() => {
    vi.resetAllMocks();
    localStorage.clear();
    dismissAllNotifications();
    site = fakeWebsite(loaded);
    writeOpenWorkflows(['wf'], 'user-a.team-a', 'wf');
  });
  afterEach(() => dismissAllNotifications());

  it('saves the tab\'s content as a copy in a new tab, then loads the latest revision into the tab it came from', async () => {
    const { result } = await inConflict();
    expect(notice('wf')!.actions.map(action => action.label)).toEqual(['Load latest', 'Save mine as a copy']);

    await press('wf', 'Save mine as a copy');
    await waitFor(() => expect(result.current.workflows.map(wf => wf.name)).toEqual(['Theirs', 'Mine (my copy)']));
    // The copy is a cloud workflow of its own with what the tab held, open and saved.
    expect(site.created().map(copy => copy.name)).toEqual(['Mine (my copy)']);
    expect(site.created()[0].description).toBe('my notes');
    expect(result.current.activeWorkflow).toMatchObject({ id: 'copy-1', name: 'Mine (my copy)', description: 'my notes' });
    expect(result.current.activeWorkflow.nodes).toEqual(loaded.nodes);
    // The original tab holds the other editor's revision and is saved again.
    expect(result.current.workflows[0]).toMatchObject({ id: 'wf', name: 'Theirs', description: '' });
    expect(site.row().name).toBe('Theirs');
    expect(result.current.cloudSaveStates).toEqual({});
    expect([...result.current.dirtyIds]).toEqual([]);
    expect(notice('wf')).toBeUndefined();
    expect(site.puts.map(put => put.status)).toEqual([409]);

    // Both tabs save from here on.
    act(() => result.current.updateWorkflow(0, { name: 'Ours' }));
    await waitFor(() => expect(site.row().name).toBe('Ours'), { timeout: 4000 });
  }, 15000);

  it('opens one copy when the action is pressed twice', async () => {
    const { result } = await inConflict();
    const action = notice('wf')!.actions.find(candidate => candidate.label === 'Save mine as a copy')!;
    await act(async () => {
      action.onClick('cloud-save-wf');
      action.onClick('cloud-save-wf');
    });
    await waitFor(() => expect(result.current.workflows[0].name).toBe('Theirs'));
    expect(result.current.workflows.map(wf => wf.id)).toEqual(['wf', 'copy-1']);
    expect(site.created()).toHaveLength(1);
    expect(website.createCloudWorkflow).toHaveBeenCalledTimes(1);
  }, 15000);

  it('makes one copy when the copy was created but the latest revision could not be loaded, and the user asks again', async () => {
    const { result } = await inConflict();
    const read = website.getCloudWorkflow.getMockImplementation()!;
    website.getCloudWorkflow.mockRejectedValueOnce(new WebsiteApiError('offline', 503));
    await press('wf', 'Save mine as a copy');
    await waitFor(() => expect(result.current.workflows).toHaveLength(2));
    // The copy exists; the tab it came from still holds its content and is still in conflict.
    expect(result.current.workflows[0].name).toBe('Mine');
    expect(result.current.cloudSaveStates.wf).toMatchObject({ phase: 'error', conflict: true });
    expect([...result.current.dirtyIds]).toEqual(['wf']);

    website.getCloudWorkflow.mockImplementation(read);
    await press('wf', 'Save mine as a copy');
    await waitFor(() => expect(result.current.workflows[0].name).toBe('Theirs'));
    expect(site.created()).toHaveLength(1);
    expect(result.current.workflows).toHaveLength(2);
    expect(result.current.cloudSaveStates).toEqual({});
  }, 15000);

  it('loads the latest revision, also after the message was closed, and exposes both ways out', async () => {
    const { result } = await inConflict();
    act(() => dismissNotification('cloud-save-wf'));
    expect(notice('wf')).toBeUndefined();
    // The tab stays marked unsaved, and the message is back with the next edit.
    expect([...result.current.dirtyIds]).toEqual(['wf']);
    act(() => result.current.updateWorkflow(0, { name: 'Mine, edited again' }));
    await waitFor(() => expect(notice('wf')).toBeDefined());
    expect(site.puts).toHaveLength(1);

    // Back at what was saved, the tab is still unsaved: it is not at a revision of its row.
    act(() => result.current.updateWorkflow(0, { name: 'Loaded', description: '' }));
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 50)); });
    expect([...result.current.dirtyIds]).toEqual(['wf']);

    await act(async () => { await result.current.loadLatest('wf'); });
    expect(result.current.activeWorkflow.name).toBe('Theirs');
    expect(result.current.cloudSaveStates).toEqual({});
    expect([...result.current.dirtyIds]).toEqual([]);
    expect(notice('wf')).toBeUndefined();
    expect(typeof result.current.saveAsCopy).toBe('function');
  }, 15000);

  it('loads the latest revision inside an MCP host with the stored secrets, and saves them on', async () => {
    site.saveElsewhere(withSecret(loaded, 'Loaded', 'real-key-2'));
    const hook = cloudEditor();
    await waitFor(() => expect(hook.result.current.activeWorkflow.name).toBe('Loaded'));
    site.saveElsewhere(withSecret(loaded, 'Theirs', 'real-key-2'));
    act(() => hook.result.current.updateWorkflow(0, { name: 'Mine' }));
    await waitFor(() => expect(notice('wf')).toBeDefined(), { timeout: 4000 });

    const calls: string[] = [];
    const runtime = new McpCloudRuntime(mcpHost(site, calls));
    runtime.teamId = 'team-a';
    installMcpRuntime(runtime);
    try {
      await act(async () => { await hook.result.current.loadLatest('wf'); });
      expect(hook.result.current.activeWorkflow.name).toBe('Theirs');
      expect(hook.result.current.activeWorkflow.nodes[0].params).toMatchObject({ api_key: 'real-key-2' });
      expect(workflowDocuments.updatedAt('wf')).toBe(site.revision());
      expect(calls).toEqual(['cloud_editor_request']);

      // The next edit saves the stored key, not a mask.
      act(() => hook.result.current.updateWorkflow(0, { name: 'Ours' }));
      await waitFor(() => expect(site.row().name).toBe('Ours'), { timeout: 4000 });
      expect(JSON.stringify(site.row().definition)).toContain('real-key-2');
      expect(JSON.stringify(site.row().definition)).not.toContain('***');
    } finally {
      installMcpRuntime(undefined);
    }
  }, 15000);

  it('saves a further edit after a save whose answer was lost, with no conflict message', async () => {
    const { result } = cloudEditor();
    await waitFor(() => expect(result.current.activeWorkflow.name).toBe('Loaded'));
    site.loseNextAnswer();
    act(() => result.current.updateWorkflow(0, { name: 'My edit 1' }));
    await waitFor(() => expect(notice('wf')).toMatchObject({ title: 'Workflow could not be saved' }), { timeout: 4000 });
    expect(site.row().name).toBe('My edit 1');

    act(() => result.current.updateWorkflow(0, { name: 'My edit 2' }));
    await waitFor(() => expect(site.row().name).toBe('My edit 2'), { timeout: 4000 });
    await waitFor(() => expect(result.current.cloudSaveStates).toEqual({}));
    expect(site.puts.map(put => put.status)).toEqual(['lost', 409, 200]);
    expect(notice('wf')).toBeUndefined();
    expect([...result.current.dirtyIds]).toEqual([]);
    expect(result.current.activeWorkflow.name).toBe('My edit 2');
  }, 15000);
});

describe('a tab alone in its collaboration room, in the editor', () => {
  const loaded = workflow('wf', 'Loaded');
  let site: ReturnType<typeof fakeWebsite>;

  /**
   * The cloud editor with collaboration on for the open tab and nobody else in
   * its room, bound to the room's document the way the collaboration unit binds
   * it. `connect(doc)` is the room opening with its content arrived,
   * `connect(null)` is it closing.
   */
  function editorInRoom() {
    const hook = renderHook(({ doc }: { doc: Y.Doc | null }) => {
      const editor = useWorkflow();
      const latest = useRef(editor);
      latest.current = editor;
      useEffect(() => {
        if (!doc) return;
        const id = latest.current.activeWorkflow.id;
        const getWorkflow = () => latest.current.workflows.find(open => open.id === id) ?? null;
        const sync = new RoomSync(doc, id, roomHost({ current: null }, {
          getWorkflow,
          applyRemote: change => latest.current.updateWorkflowFromRoom(id, change),
          // A team member, whose tab is checked against the saved row.
          role: () => 'cloudMember',
          savedBase: () => rowBase(workflowDocuments, id, getWorkflow()),
        }));
        sync.start(true);
        return () => sync.stop();
      }, [doc]);
      return editor;
    }, { wrapper: signedIn(), initialProps: { doc: null as Y.Doc | null } });
    return { ...hook, connect: (doc: Y.Doc | null) => act(() => hook.rerender({ doc })) };
  }

  /** The tab filled its room with its workflow, and the socket dropped: the room hands that workflow back on the next connection. */
  async function awayFromItsOwnRoom() {
    const hook = editorInRoom();
    await waitFor(() => expect(hook.result.current.activeWorkflow.name).toBe('Loaded'));
    const room = new Y.Doc();
    hook.connect(room);
    expect(room.getMap('nodes').size).toBe(1);
    // What the collaboration unit writes once the room holds the saved workflow:
    // the revision the room is at, for whoever opens it later.
    writeRoomStamp(room, {
      revision: workflowDocuments.updatedAt('wf')!, content: roomContentId(hook.result.current.activeWorkflow),
    });
    hook.connect(null);
    expect(workflowDocuments.isRoomFed('wf')).toBe(false);
    return { ...hook, room };
  }

  beforeEach(() => {
    vi.resetAllMocks();
    localStorage.clear();
    dismissAllNotifications();
    site = fakeWebsite(loaded);
    writeOpenWorkflows(['wf'], 'user-a.team-a', 'wf');
  });
  afterEach(() => dismissAllNotifications());

  it('is not fed by its room when the room hands it back its own content, and detects a write from elsewhere', async () => {
    const { result, room, connect } = await awayFromItsOwnRoom();
    const before = result.current.activeWorkflow;
    const saved = workflowSaveKey(before);
    const sent = site.puts.length;
    connect(room);
    // The room holds what the tab holds: the two are bound and the tab is handed nothing.
    // So there is nothing to save, and no mark.
    expect(result.current.activeWorkflow.nodes).toBe(before.nodes);
    expect(result.current.activeWorkflow).toMatchObject({ name: 'Loaded', nodes: loaded.nodes, edges: [] });
    expect(workflowSaveKey(result.current.activeWorkflow)).toBe(saved);
    expect(workflowDocuments.isRoomFed('wf')).toBe(false);
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 1200)); });
    expect(result.current.cloudSaveStates).toEqual({});
    expect(site.puts.length).toBe(sent);

    // A teammate without collaboration, another browser tab or an MCP update saves the row.
    site.saveElsewhere({ ...loaded, name: 'Saved outside the room' });
    const outside = site.revision();
    act(() => result.current.updateWorkflow(0, { name: 'Mine' }));
    await waitFor(() => expect(notice('wf')).toMatchObject({ title: 'Someone else changed this workflow' }), { timeout: 4000 });
    expect(site.puts.slice(sent).map(put => put.status)).toEqual([409]);
    expect(site.row()).toMatchObject({ name: 'Saved outside the room', updatedAt: outside });
    expect(result.current.cloudSaveStates.wf).toMatchObject({ phase: 'error', conflict: true });
    expect(result.current.activeWorkflow.name).toBe('Mine');
  }, 15000);

  it('keeps a rename made away from the room when the room hands the workflow back, and gives the room the new name', async () => {
    const { result, room, connect } = await awayFromItsOwnRoom();
    expect(room.getMap('meta').get('name')).toBe('Loaded');
    act(() => result.current.updateWorkflow(0, { name: 'Renamed' }));
    await waitFor(() => expect(site.row().name).toBe('Renamed'), { timeout: 4000 });
    await waitFor(() => expect(result.current.cloudSaveStates).toEqual({}));
    const sent = site.puts.length;

    connect(room);
    expect(result.current.activeWorkflow.name).toBe('Renamed');
    expect(room.getMap('meta').get('name')).toBe('Renamed');
    // Nothing puts the old name back into the row.
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 1200)); });
    expect(site.row().name).toBe('Renamed');
    expect(site.puts.slice(sent).every(put => put.status === 200)).toBe(true);
    expect(workflowDocuments.isRoomFed('wf')).toBe(false);
  }, 15000);

  it('does not write its own content from the room over a write that reached the row first', async () => {
    const { result, room, connect } = await awayFromItsOwnRoom();
    site.saveElsewhere({ ...loaded, name: 'Saved outside the room' });
    const outside = site.revision();
    // Coming back hands the tab its own content in the room's form: neither that nor the next edit may replace the row.
    connect(room);
    expect(workflowDocuments.isRoomFed('wf')).toBe(false);
    act(() => result.current.updateWorkflow(0, { description: 'my notes' }));
    await waitFor(() => expect(notice('wf')).toMatchObject({ title: 'Someone else changed this workflow' }), { timeout: 4000 });
    expect(site.puts.length).toBeGreaterThan(0);
    expect(site.puts.every(put => put.status === 409)).toBe(true);
    expect(site.row()).toMatchObject({ name: 'Saved outside the room', updatedAt: outside });
    expect(result.current.cloudSaveStates.wf).toMatchObject({ phase: 'error', conflict: true });
  }, 15000);

  it('is fed by its room when the room hands it what others made there, until that is saved', async () => {
    const { result, room, connect } = await awayFromItsOwnRoom();
    // While this tab was away someone edited the workflow in the room, and left.
    const theirs = { id: 'trim', type: 'fastp', position: [300, 20] as [number, number], params: { threads: 2 } };
    workflowToDoc({ ...loaded, nodes: [...loaded.nodes, theirs] }, room);
    connect(room);
    expect(result.current.activeWorkflow.nodes.map(node => node.id)).toEqual(['align', 'trim']);
    expect(workflowDocuments.isRoomFed('wf')).toBe(true);
    // The save of what it took confirms its revision: from there on it is checked like any other tab.
    await waitFor(() => expect(site.row().definition.nodes).toHaveLength(2), { timeout: 4000 });
    await waitFor(() => expect(result.current.cloudSaveStates).toEqual({}));
    expect(workflowDocuments.isRoomFed('wf')).toBe(false);
  }, 15000);
});
