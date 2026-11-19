import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Workflow } from '../types';

const website = vi.hoisted(() => ({
  createCloudWorkflow: vi.fn(), getCloudWorkflow: vi.fn(), saveCloudWorkflow: vi.fn(),
}));
vi.mock('../api/website', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/website')>()), ...website,
}));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));

import { rowToWorkflow, WebsiteApiError, workflowDefinition, type WorkflowRow } from '../api/website';
import { CloudSaveQueue, cloudDraftsKey, type CloudSaveHost } from '../features/workflow/cloudSaveQueue';
import { WorkflowDocuments } from '../features/workflow/documents';
import { normalizeWorkflow, workflowSaveKey, type OpenWorkflow } from '../features/workflow/openWorkflow';

const SCOPE = 'user-a.team-a';
const CONTEXT = { expectedUserId: 'user-a', expectedTeamId: 'team-a' };
const REV_1 = '2026-11-19T10:00:00.000Z';
const REV_2 = '2026-11-19T10:05:00.000Z';
const REV_3 = '2026-11-19T10:09:00.000Z';

function workflow(id: string, name = id): OpenWorkflow {
  return normalizeWorkflow({ id, version: '2.0', app: 'bionodulo', name, description: '', nodes: [], edges: [], groups: [], outputs: {}, parameters: [] });
}

/** The row as the website returns it: read through the real mapping, so it carries its revision. */
function row(wf: Workflow, updatedAt: string): Workflow {
  const stored: WorkflowRow = { id: wf.id!, name: wf.name, description: null, definition: workflowDefinition(wf), updatedAt };
  return rowToWorkflow(stored);
}

function setup(scope: string | null = SCOPE) {
  const documents = new WorkflowDocuments();
  let mounted = true;
  const host: CloudSaveHost & { setRequestId: ReturnType<typeof vi.fn>; onCreated: ReturnType<typeof vi.fn> } = {
    documents, isMounted: () => mounted, setRequestId: vi.fn(), onCreated: vi.fn(),
  };
  const queue = new CloudSaveQueue(scope, scope ? CONTEXT : null, host);
  return { documents, host, queue, unmount: () => { mounted = false; } };
}

async function settle(milliseconds = 0) {
  await vi.advanceTimersByTimeAsync(milliseconds);
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

describe('CloudSaveQueue', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.resetAllMocks();
    website.saveCloudWorkflow.mockResolvedValue({ updatedAt: REV_2 });
  });
  afterEach(() => vi.useRealTimers());

  it('saves an edited row once its edits pause, naming the revision it was read at, and takes the new one from the answer', async () => {
    const { queue, documents } = setup();
    const loaded = workflow('a');
    queue.trackServerRow(loaded, REV_1);
    queue.sync([loaded], true);
    expect(queue.getStates()).toEqual({});

    const edited = { ...loaded, name: 'edited' };
    queue.sync([edited], true);
    expect(queue.getStates().a).toEqual({ key: workflowSaveKey(edited), phase: 'pending' });
    expect(documents.saveStatus('a')).toBe('saving');
    await settle(1199);
    expect(website.saveCloudWorkflow).not.toHaveBeenCalled();
    await settle(1);
    expect(website.saveCloudWorkflow).toHaveBeenCalledExactlyOnceWith(edited, { ...CONTEXT, expectedUpdatedAt: REV_1 });
    expect(queue.getStates()).toEqual({});
    expect(documents.baseline('a')).toEqual({ savedKey: workflowSaveKey(edited), updatedAt: REV_2, conflict: false });
    expect(documents.saveStatus('a')).toBe('saved');

    // The next save names the revision the first one produced.
    queue.sync([{ ...edited, name: 'again' }], true);
    await settle(1200);
    expect(website.saveCloudWorkflow.mock.calls[1][1]).toEqual({ ...CONTEXT, expectedUpdatedAt: REV_2 });
  });

  it('sends no revision when none is known, and forgets one a save did not report', async () => {
    const { queue, documents } = setup();
    const loaded = workflow('a');
    queue.trackServerRow(loaded);
    queue.sync([{ ...loaded, name: 'edited' }], true);
    await settle(1200);
    expect(website.saveCloudWorkflow.mock.calls[0][1]).toEqual(CONTEXT);

    website.saveCloudWorkflow.mockResolvedValueOnce(undefined);
    queue.sync([{ ...loaded, name: 'again' }], true);
    await settle(1200);
    expect(website.saveCloudWorkflow.mock.calls[1][1]).toEqual({ ...CONTEXT, expectedUpdatedAt: REV_2 });
    expect(documents.updatedAt('a')).toBeUndefined();
  });

  it('debounces every tab on its own and does not let one tab reset another\'s timer', async () => {
    const { queue } = setup();
    const a = workflow('a');
    const b = workflow('b');
    queue.trackServerRow(a, REV_1);
    queue.trackServerRow(b, REV_1);
    const editedA = { ...a, name: 'a edited' };
    queue.sync([editedA, b], true);
    await settle(800);
    const editedB = { ...b, name: 'b edited' };
    queue.sync([editedA, editedB], true);
    await settle(400);
    expect(website.saveCloudWorkflow.mock.calls.map(call => call[0].id)).toEqual(['a']);
    await settle(800);
    expect(website.saveCloudWorkflow.mock.calls.map(call => call[0].id)).toEqual(['a', 'b']);
  });

  it('sends one tab\'s writes in edit order, the later one with the revision of the earlier', async () => {
    const { queue } = setup();
    const loaded = workflow('a');
    queue.trackServerRow(loaded, REV_1);
    const first = deferred<{ updatedAt: string }>();
    website.saveCloudWorkflow.mockReturnValueOnce(first.promise).mockResolvedValueOnce({ updatedAt: REV_3 });
    const one = { ...loaded, name: 'one' };
    queue.sync([one], true);
    await settle(1200);
    const two = { ...loaded, name: 'two' };
    queue.sync([two], true);
    await settle(1200);
    expect(website.saveCloudWorkflow).toHaveBeenCalledTimes(1);
    expect(queue.getStates().a).toMatchObject({ key: workflowSaveKey(two) });

    first.resolve({ updatedAt: REV_2 });
    await settle();
    expect(website.saveCloudWorkflow).toHaveBeenCalledTimes(2);
    expect(website.saveCloudWorkflow.mock.calls[1]).toEqual([two, { ...CONTEXT, expectedUpdatedAt: REV_2 }]);
    expect(queue.getStates()).toEqual({});
  });

  it('keeps a failed save unsaved and sends nothing more until a retry', async () => {
    const { queue, documents } = setup();
    const loaded = workflow('a');
    queue.trackServerRow(loaded, REV_1);
    website.saveCloudWorkflow.mockRejectedValueOnce(new WebsiteApiError('offline', 503));
    const edited = { ...loaded, name: 'edited' };
    queue.sync([edited], true);
    await settle(1200);
    expect(queue.getStates().a).toEqual({ key: workflowSaveKey(edited), phase: 'error' });
    expect(documents.saveStatus('a')).toBe('error');
    queue.sync([edited], true);
    await settle(5000);
    expect(website.saveCloudWorkflow).toHaveBeenCalledTimes(1);

    queue.retry(edited);
    await settle();
    expect(website.saveCloudWorkflow).toHaveBeenCalledTimes(2);
    expect(queue.getStates()).toEqual({});
  });

  it('marks the tab in conflict when the row moved on, and holds its saves back until the newer revision is taken', async () => {
    const { queue, documents } = setup();
    const loaded = workflow('a');
    queue.trackServerRow(loaded, REV_1);
    website.saveCloudWorkflow.mockRejectedValue(new WebsiteApiError('Workflow changed since it was opened.', 409));
    const theirs = row({ ...loaded, name: 'theirs' }, REV_2);
    website.getCloudWorkflow.mockResolvedValue(theirs);
    const mine = { ...loaded, name: 'mine' };
    queue.sync([mine], true);
    await settle(1200);
    expect(website.getCloudWorkflow).toHaveBeenCalledExactlyOnceWith('a');
    expect(documents.isConflicted('a')).toBe(true);
    expect(queue.getStates().a).toEqual({ key: workflowSaveKey(mine), phase: 'error', conflict: true });
    expect(documents.saveStatus('a')).toBe('conflict');

    // Further edits are kept unsaved without another request.
    const more = { ...mine, name: 'mine, edited again' };
    queue.sync([more], true);
    await settle(5000);
    expect(website.saveCloudWorkflow).toHaveBeenCalledTimes(1);
    expect(queue.getStates().a).toEqual({ key: workflowSaveKey(more), phase: 'error', conflict: true });
    await expect(queue.saveNow(more)).rejects.toThrow();
    expect(website.saveCloudWorkflow).toHaveBeenCalledTimes(1);

    // Loading the newer revision ends the conflict; the next edit is saved against it.
    const adopted = normalizeWorkflow(theirs);
    queue.adopt(adopted, REV_2);
    expect(documents.baseline('a')).toEqual({ savedKey: workflowSaveKey(adopted), updatedAt: REV_2, conflict: false });
    expect(queue.getStates()).toEqual({});
    website.saveCloudWorkflow.mockReset().mockResolvedValue({ updatedAt: REV_3 });
    queue.sync([{ ...adopted, name: 'ours' }], true);
    await settle(1200);
    expect(website.saveCloudWorkflow.mock.calls[0][1]).toEqual({ ...CONTEXT, expectedUpdatedAt: REV_2 });
  });

  it('treats a 409 for a row that did not move as a failed save, not a conflict', async () => {
    const { queue, documents } = setup();
    const loaded = workflow('a');
    queue.trackServerRow(loaded, REV_1);
    // The website also answers 409 when the sign-in changed.
    website.saveCloudWorkflow.mockRejectedValueOnce(new WebsiteApiError('Your signed-in account or team changed.', 409));
    website.getCloudWorkflow.mockResolvedValueOnce(row(loaded, REV_1));
    const edited = { ...loaded, name: 'edited' };
    queue.sync([edited], true);
    await settle(1200);
    expect(documents.isConflicted('a')).toBe(false);
    expect(queue.getStates().a).toEqual({ key: workflowSaveKey(edited), phase: 'error' });

    // So is a row that cannot be read at all.
    website.saveCloudWorkflow.mockRejectedValueOnce(new WebsiteApiError('Your signed-in account or team changed.', 409));
    website.getCloudWorkflow.mockRejectedValueOnce(new WebsiteApiError('Workflow not found', 404));
    queue.retry(edited);
    await settle();
    expect(documents.isConflicted('a')).toBe(false);
  });

  it('does not hold the saves of a live shared session to a revision', async () => {
    const { queue, documents } = setup();
    const loaded = workflow('a');
    queue.trackServerRow(loaded, REV_1);
    documents.setShared('a');
    queue.sync([{ ...loaded, name: 'merged' }], true);
    await settle(1200);
    expect(website.saveCloudWorkflow.mock.calls[0][1]).toEqual(CONTEXT);
    expect(documents.updatedAt('a')).toBeUndefined();

    // Out of the session, the first save still names none, and records the one it gets.
    documents.setShared(null);
    queue.sync([{ ...loaded, name: 'alone again' }], true);
    await settle(1200);
    expect(website.saveCloudWorkflow.mock.calls[1][1]).toEqual(CONTEXT);
    expect(documents.updatedAt('a')).toBe(REV_2);
  });

  it('holds back a tab the host found changed while it had unsaved edits', async () => {
    const { queue, documents } = setup();
    const loaded = workflow('a');
    queue.trackServerRow(loaded, REV_1);
    const edited = { ...loaded, name: 'edited' };
    queue.sync([edited], true);
    expect(queue.isDirty(edited)).toBe(true);
    queue.markConflict(edited);
    await settle(5000);
    expect(website.saveCloudWorkflow).not.toHaveBeenCalled();
    expect(documents.isConflicted('a')).toBe(true);
    expect(queue.getStates().a).toEqual({ key: workflowSaveKey(edited), phase: 'error', conflict: true });
  });

  it('saves at once for a run and reports the outcome, behind a save already on its way', async () => {
    const { queue, documents } = setup();
    const loaded = workflow('a');
    queue.trackServerRow(loaded, REV_1);
    const slow = deferred<{ updatedAt: string }>();
    website.saveCloudWorkflow.mockReturnValueOnce(slow.promise).mockResolvedValueOnce({ updatedAt: REV_3 });
    const one = { ...loaded, name: 'one' };
    queue.sync([one], true);
    await settle(1200);
    const two = { ...loaded, name: 'two' };
    const saved = vi.fn();
    void queue.saveNow(two).then(saved);
    await settle();
    expect(website.saveCloudWorkflow).toHaveBeenCalledTimes(1);
    expect(saved).not.toHaveBeenCalled();
    slow.resolve({ updatedAt: REV_2 });
    await settle();
    expect(website.saveCloudWorkflow.mock.calls[1]).toEqual([two, { ...CONTEXT, expectedUpdatedAt: REV_2 }]);
    expect(saved).toHaveBeenCalledOnce();
    expect(documents.updatedAt('a')).toBe(REV_3);

    website.saveCloudWorkflow.mockRejectedValueOnce(new WebsiteApiError('Workflow update rejected', 500));
    await expect(queue.saveNow({ ...two, name: 'three' })).rejects.toThrow('Workflow update rejected');
  });

  it('creates a draft\'s row once, under a request key stored before the request', async () => {
    const { queue, host, documents } = setup();
    const draft = workflow('draft', 'Imported');
    const creating = deferred<Workflow>();
    website.createCloudWorkflow.mockImplementationOnce((_name: string, options: { clientRequestId: string }) => {
      // The key is already in the browser when the request leaves.
      const stored = JSON.parse(localStorage.getItem(cloudDraftsKey(SCOPE)!) || '[]') as Workflow[];
      expect(stored.map(item => item.cloudRequestId)).toEqual([options.clientRequestId]);
      return creating.promise;
    });
    queue.sync([draft], false);
    expect(website.createCloudWorkflow).not.toHaveBeenCalled();
    queue.sync([draft], true);
    queue.sync([draft], true);
    expect(website.createCloudWorkflow).toHaveBeenCalledTimes(1);
    const [name, options] = website.createCloudWorkflow.mock.calls[0];
    expect(name).toBe('Imported');
    expect(options).toMatchObject({ ...CONTEXT, workflow: expect.objectContaining({ id: 'draft' }) });
    expect(host.setRequestId).toHaveBeenCalledExactlyOnceWith('draft', options.clientRequestId);
    expect(queue.getStates().draft.phase).toBe('creating');

    const history = documents.historyFor('owner', 'draft', draft);
    const created = row({ ...draft, id: 'row-1' }, REV_1);
    creating.resolve(created);
    await settle();
    expect(host.onCreated).toHaveBeenCalledExactlyOnceWith('draft', 'row-1', false);
    expect(queue.isServerBacked('row-1')).toBe(true);
    expect(queue.getStates()).toEqual({});
    expect(documents.baseline('row-1')).toEqual({ savedKey: workflowSaveKey(created), updatedAt: REV_1, conflict: false });
    // The tab keeps its undo steps under the row's id.
    expect(documents.historyFor('owner', 'row-1', draft)).toBe(history);
  });

  it('retries a failed creation with the same key, and only when asked', async () => {
    const { queue } = setup();
    const draft = { ...workflow('draft', 'Imported'), cloudRequestId: '123e4567-e89b-42d3-a456-426614174000' };
    website.createCloudWorkflow.mockRejectedValueOnce(new Error('lost response'));
    queue.sync([draft], true);
    await settle();
    expect(queue.getStates().draft.phase).toBe('error');
    queue.sync([draft], true);
    await settle(5000);
    expect(website.createCloudWorkflow).toHaveBeenCalledTimes(1);

    website.createCloudWorkflow.mockResolvedValueOnce(row({ ...draft, id: 'row-1' }, REV_1));
    queue.retry(draft);
    await settle();
    expect(website.createCloudWorkflow).toHaveBeenCalledTimes(2);
    expect(website.createCloudWorkflow.mock.calls.map(call => call[1].clientRequestId))
      .toEqual([draft.cloudRequestId, draft.cloudRequestId]);
  });

  it('keeps a draft unsaved when the browser cannot store its request key', async () => {
    const { queue } = setup();
    const storage = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new DOMException('Quota', 'QuotaExceededError'); });
    try {
      queue.sync([workflow('draft', 'Imported')], true);
      expect(queue.getStates().draft.phase).toBe('error');
      expect(website.createCloudWorkflow).not.toHaveBeenCalled();
    } finally { storage.mockRestore(); }
  });

  it('tells the editor when the user closed a draft before its row arrived', async () => {
    const { queue, host } = setup();
    const draft = workflow('draft', 'Imported');
    const creating = deferred<Workflow>();
    website.createCloudWorkflow.mockReturnValueOnce(creating.promise);
    queue.sync([draft], true);
    queue.close(new Set(['draft']));
    expect(queue.getStates()).toEqual({});
    expect(localStorage.getItem(cloudDraftsKey(SCOPE)!)).toBe('[]');
    creating.resolve(row({ ...draft, id: 'row-1' }, REV_1));
    await settle();
    expect(host.onCreated).toHaveBeenCalledExactlyOnceWith('draft', 'row-1', true);
  });

  it('drops a pending save and the state of a tab that closes', async () => {
    const { queue } = setup();
    const loaded = workflow('a');
    queue.trackServerRow(loaded, REV_1);
    queue.sync([{ ...loaded, name: 'edited' }], true);
    queue.close(new Set(['a']));
    await settle(5000);
    expect(website.saveCloudWorkflow).not.toHaveBeenCalled();
    expect(queue.getStates()).toEqual({});
  });

  it('writes nothing and changes nothing once it is retired, also for requests already on their way', async () => {
    const { queue, documents, host } = setup();
    const loaded = workflow('a');
    const draft = workflow('draft', 'Imported');
    queue.trackServerRow(loaded, REV_1);
    const saving = deferred<{ updatedAt: string }>();
    const creating = deferred<Workflow>();
    website.saveCloudWorkflow.mockReturnValueOnce(saving.promise);
    website.createCloudWorkflow.mockReturnValueOnce(creating.promise);
    const edited = { ...loaded, name: 'edited' };
    queue.sync([edited, draft], true);
    await settle(1200);
    const states = queue.getStates();

    queue.retire();
    expect(queue.alive()).toBe(false);
    saving.resolve({ updatedAt: REV_2 });
    creating.resolve(row({ ...draft, id: 'row-1' }, REV_1));
    await settle();
    expect(documents.updatedAt('a')).toBe(REV_1);
    expect(host.onCreated).not.toHaveBeenCalled();
    expect(queue.getStates()).toBe(states);

    queue.sync([{ ...edited, name: 'later' }], true);
    queue.schedule(edited, true);
    queue.retry(edited);
    await queue.saveNow(edited);
    await settle(5000);
    expect(website.saveCloudWorkflow).toHaveBeenCalledTimes(1);
    expect(website.createCloudWorkflow).toHaveBeenCalledTimes(1);
  });

  it('is done when its editor is gone', async () => {
    const { queue, unmount } = setup();
    const loaded = workflow('a');
    queue.trackServerRow(loaded, REV_1);
    queue.sync([{ ...loaded, name: 'edited' }], true);
    unmount();
    await settle(5000);
    expect(website.saveCloudWorkflow).not.toHaveBeenCalled();
  });

  it('parks a session and takes it up again with what was unsaved waiting for a retry', async () => {
    const first = setup();
    const saved = workflow('saved');
    const dirty = workflow('dirty');
    const draft = workflow('draft', 'Imported');
    first.queue.trackServerRow(saved, REV_1);
    first.queue.trackServerRow(dirty, REV_2);
    const editedDirty = { ...dirty, name: 'unsaved edit' };
    website.createCloudWorkflow.mockRejectedValueOnce(new Error('offline'));
    first.queue.sync([saved, editedDirty, draft], true);
    await settle();
    const parked = first.queue.park();
    expect(first.queue.alive()).toBe(false);
    await settle(5000);
    expect(website.saveCloudWorkflow).not.toHaveBeenCalled();

    // The next queue of the same account and team starts from other documents' state.
    const next = setup();
    next.queue.restore(parked, [saved, editedDirty, draft]);
    expect(next.queue.isServerBacked('saved')).toBe(true);
    expect(next.documents.baseline('dirty')).toEqual({ savedKey: workflowSaveKey(dirty), updatedAt: REV_2, conflict: false });
    expect(next.queue.getStates()).toEqual({
      dirty: { key: workflowSaveKey(editedDirty), phase: 'error' },
      draft: { key: workflowSaveKey(draft), phase: 'error' },
    });
    next.queue.sync([saved, editedDirty, draft], true);
    await settle(5000);
    expect(website.saveCloudWorkflow).not.toHaveBeenCalled();
    expect(website.createCloudWorkflow).toHaveBeenCalledTimes(1);

    next.queue.retry(editedDirty);
    await settle();
    expect(website.saveCloudWorkflow).toHaveBeenCalledExactlyOnceWith(editedDirty, { ...CONTEXT, expectedUpdatedAt: REV_2 });
  });

  it('creates and saves nothing without an account', async () => {
    const { queue } = setup(null);
    const loaded = workflow('a');
    queue.trackServerRow(loaded);
    const edited = { ...loaded, name: 'edited' };
    queue.sync([edited, workflow('draft', 'Imported')], true);
    await settle(1200);
    expect(website.saveCloudWorkflow).not.toHaveBeenCalled();
    expect(website.createCloudWorkflow).not.toHaveBeenCalled();
    expect(queue.getStates().a).toEqual({ key: workflowSaveKey(edited), phase: 'error' });
    expect(queue.getStates().draft.phase).toBe('error');
  });
});
