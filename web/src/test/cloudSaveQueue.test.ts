import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Workflow } from '../types';

const website = vi.hoisted(() => ({
  createCloudWorkflow: vi.fn(), getCloudWorkflow: vi.fn(), saveCloudWorkflow: vi.fn(),
}));
vi.mock('../api/website', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/website')>()), ...website,
}));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));

import type { WorkflowRow } from '@bionodulo/contract';
import { rowToWorkflow, WebsiteApiError, workflowDefinition } from '../api/website';
import { CloudSaveQueue, cloudDraftsKey, LIVE_ROOM_WINS, STAMP_WAIT_MS, type CloudSaveHost } from '../features/workflow/cloudSaveQueue';
import '../features/workflow/newest';
import { WorkflowDocuments } from '../features/workflow/documents';
import { normalizeWorkflow, workflowSaveKey, type OpenWorkflow } from '../features/workflow/openWorkflow';

const SCOPE = 'user-a.team-a';
const CONTEXT = { expectedUserId: 'user-a', expectedTeamId: 'team-a' };
const REV_1 = '2026-11-19T10:00:00.000Z';
const REV_2 = '2026-11-19T10:05:00.000Z';
const REV_3 = '2026-11-19T10:09:00.000Z';

function workflow(id: string, name = id): OpenWorkflow {
  return normalizeWorkflow({ id, version: '2.0', app: 'bionodulo', name, description: '', nodes: [], edges: [], outputs: {}, parameters: [] });
}

/** The row as the website returns it: read through the real mapping, so it carries its revision. */
function row(wf: Workflow, updatedAt: string): Workflow {
  const stored: WorkflowRow = { id: wf.id!, name: wf.name, description: null, definition: workflowDefinition(wf), updatedAt };
  return rowToWorkflow(stored);
}

function setup(scope: string | null = SCOPE) {
  const documents = new WorkflowDocuments();
  let mounted = true;
  let current = scope;
  const host: CloudSaveHost & { setRequestId: ReturnType<typeof vi.fn>; onCreated: ReturnType<typeof vi.fn> } = {
    documents, isMounted: () => mounted, currentScope: () => current, setRequestId: vi.fn(), onCreated: vi.fn(),
  };
  const queue = new CloudSaveQueue(scope, scope ? CONTEXT : null, host);
  return {
    documents, host, queue,
    unmount: () => { mounted = false; },
    /** The editor moves to another account or team (or back). */
    switchScope: (next: string | null) => { current = next; },
  };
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

  describe('while a run reads the row', () => {
    const loaded = workflow('a');
    const edited = { ...loaded, name: 'edited' };
    const names = () => website.saveCloudWorkflow.mock.calls.map(([wf]) => (wf as Workflow).name);

    it('keeps a save that falls due back, still as scheduled, and sends it once when the last run is done', async () => {
      const { queue } = setup();
      queue.trackServerRow(loaded, REV_1);
      const release = queue.hold('a');
      const other = queue.hold('a');
      queue.sync([edited], true);
      await settle(5000);
      // A render that changes nothing does not schedule a second one.
      queue.sync([edited], true);
      await settle(5000);
      expect(names()).toEqual([]);
      expect(queue.getStates().a).toMatchObject({ phase: 'pending' });

      release();
      release();
      await settle(5000);
      expect(names()).toEqual([]);
      other();
      await settle();
      expect(names()).toEqual(['edited']);
      expect(queue.getStates()).toEqual({});
      await settle(5000);
      expect(names()).toEqual(['edited']);
    });

    it('sends only the newest edit, and leaves a save whose time has not come to its timer', async () => {
      const { queue } = setup();
      queue.trackServerRow(loaded, REV_1);
      const release = queue.hold('a');
      queue.sync([edited], true);
      await settle(1300);
      queue.sync([{ ...edited, name: 'newer' }], true);
      release();
      await settle(1199);
      expect(names()).toEqual([]);
      await settle(1);
      expect(names()).toEqual(['newer']);
    });

    it('does not keep back the save a run asks for, nor another tab\'s', async () => {
      const { queue } = setup();
      queue.trackServerRow(loaded, REV_1);
      queue.trackServerRow(workflow('b'), REV_1);
      const release = queue.hold('a');
      queue.sync([edited, { ...workflow('b'), name: 'b edited' }], true);
      await settle(1200);
      expect(names()).toEqual(['b edited']);
      await queue.saveNow({ ...edited, name: 'row 1' });
      expect(names()).toEqual(['b edited', 'row 1']);
      // The row's save took the place of the one that was waiting.
      release();
      await settle(1200);
      expect(names()).toEqual(['b edited', 'row 1']);
    });

    it('sends nothing after the account changed or the queue was given up', async () => {
      for (const leave of [
        (at: ReturnType<typeof setup>) => at.switchScope('user-b.team-b'),
        (at: ReturnType<typeof setup>) => at.queue.dispose(),
      ]) {
        const at = setup();
        at.queue.trackServerRow(loaded, REV_1);
        const release = at.queue.hold('a');
        at.queue.sync([edited], true);
        await settle(1200);
        leave(at);
        release();
        await settle(5000);
        expect(names()).toEqual([]);
      }
    });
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

  describe('an edit over a row of a sample sheet', () => {
    const own = workflow('a');
    const sheet = { ...own, name: 'S0' };
    const edited = { ...own, name: 'edited' };
    /** What was sent, with what the audit log is told of it. */
    const sent = () => website.saveCloudWorkflow.mock.calls.map(([wf, { audit }]) => `${(wf as Workflow).name}:${Object.keys(audit ?? {}).join()}`);
    const refused = () => new WebsiteApiError('Workflow changed since it was opened.', 409);

    /** The tab's row holds a row of a sheet. */
    async function withSheet() {
      const editor = setup();
      editor.queue.trackServerRow(own, REV_1);
      website.saveCloudWorkflow.mockClear();
      await editor.queue.saveSheetRow(sheet, own);
      expect(sent()).toEqual(['S0:sheet']);
      website.saveCloudWorkflow.mockClear();
      return editor;
    }

    it('is a save of its own, behind what was there before the sheet, also in a run of the edited workflow and before the next row', async () => {
      const { queue } = await withSheet();
      await queue.saveNow(edited);
      expect(sent()).toEqual(['a:sheet', 'edited:']);
      website.saveCloudWorkflow.mockClear();
      await queue.saveSheetRow(sheet, edited);
      await queue.saveSheetRow({ ...own, name: 'S1' }, own);
      expect(sent()).toEqual(['S0:sheet', 'edited:sheet', 'a:', 'S1:sheet']);
    });

    it('follows at a retry when it failed, and what was there is not put back twice', async () => {
      const { queue, documents } = await withSheet();
      website.saveCloudWorkflow.mockResolvedValueOnce({ updatedAt: REV_3 }).mockRejectedValueOnce(new Error('offline'));
      queue.sync([edited], true);
      await settle(1200);
      expect(sent()).toEqual(['a:sheet', 'edited:']);
      expect(queue.getStates().a).toEqual({ key: workflowSaveKey(edited), phase: 'error' });
      expect(documents.savedKey('a')).toBe(workflowSaveKey(own));
      queue.retry(edited);
      await settle();
      expect(sent()).toEqual(['a:sheet', 'edited:', 'edited:']);
      expect(queue.getStates()).toEqual({});
    });

    it('finds the row of the sheet whose answer was lost', async () => {
      const { queue } = setup();
      queue.trackServerRow(own, REV_1);
      website.saveCloudWorkflow.mockRejectedValueOnce(new Error('answer lost'));
      await expect(queue.saveSheetRow(sheet, own)).rejects.toThrow('answer lost');
      website.saveCloudWorkflow.mockRejectedValueOnce(refused());
      website.getCloudWorkflow.mockResolvedValue(row(sheet, REV_2));
      await queue.saveNow(edited);
      // The second is refused, and its refusal shows the row of the sheet.
      expect(sent()).toEqual(['S0:sheet', 'edited:', 'a:sheet', 'edited:']);
      // Taken over from the row as it is, the sheet's values are the tab's own.
      const taken = setup();
      taken.queue.trackServerRow(own, REV_1);
      website.saveCloudWorkflow.mockRejectedValueOnce(new Error('answer lost'));
      await expect(taken.queue.saveSheetRow(sheet, own)).rejects.toThrow('answer lost');
      taken.queue.adopt(sheet, REV_2);
      website.saveCloudWorkflow.mockClear();
      await taken.queue.saveNow(edited);
      expect(sent()).toEqual(['edited:']);
    });

    it('puts nothing back over what somebody else saved since', async () => {
      const theirs = { ...own, name: 'theirs' };
      website.getCloudWorkflow.mockResolvedValue(row(theirs, REV_3));
      // Met by the refusal of the save, or before it; the tab then takes what the row holds.
      const met = await withSheet();
      website.saveCloudWorkflow.mockRejectedValueOnce(refused());
      await expect(met.queue.saveNow(edited)).rejects.toThrow();
      expect(met.documents.isConflicted('a')).toBe(true);
      const told = await withSheet();
      told.queue.meetNewerRow(edited, row(theirs, REV_3), REV_3);
      for (const take of [() => met.queue.adopt(theirs, REV_3), () => told.queue.settleWithRoom('a', REV_3)]) await take();
      for (const { queue } of [met, told]) {
        website.saveCloudWorkflow.mockClear();
        await queue.saveNow(edited);
        expect(sent()).toEqual(['edited:']);
      }
      // In a live session the edit goes on from a colleague's save.
      const room = await withSheet();
      room.queue.setShared('a');
      room.documents.noteRoomStamp('a', REV_3);
      website.saveCloudWorkflow.mockRejectedValueOnce(refused());
      await room.queue.saveNow(edited);
      expect(sent()).toEqual(['a:sheet', 'edited:']);
    });

    it('stays unsaved when it is taken back while the row is put back', async () => {
      const { queue } = await withSheet();
      const back = deferred<{ updatedAt: string }>();
      website.saveCloudWorkflow.mockReturnValueOnce(back.promise);
      queue.sync([edited], true);
      await settle(1200);
      queue.sync([own], true);
      back.resolve({ updatedAt: REV_3 });
      await settle();
      // The edit was on its way: the row holds it until the tab's own content is saved over it.
      expect(sent()).toEqual(['a:sheet', 'edited:']);
      expect(queue.getStates().a).toEqual({ key: workflowSaveKey(own), phase: 'pending' });
      await settle(1200);
      expect(sent()).toEqual(['a:sheet', 'edited:', 'a:']);
      expect(queue.getStates()).toEqual({});
    });
  });

  describe('a row that holds links its tab leaves out', () => {
    const opened = workflow('a');

    async function writesOnce({ queue }: ReturnType<typeof setup>, revision: string) {
      queue.sync([opened], true);
      await settle(5000);
      expect(website.saveCloudWorkflow).not.toHaveBeenCalled();
      expect(queue.getStates()).toEqual({});

      await queue.saveNow(opened);
      expect(website.saveCloudWorkflow).toHaveBeenCalledExactlyOnceWith(opened, { ...CONTEXT, expectedUpdatedAt: revision });
      expect(queue.getStates()).toEqual({});
      await queue.saveNow(opened);
      expect(website.saveCloudWorkflow).toHaveBeenCalledTimes(1);
    }

    it('is written by the first save or run although nothing was edited, and not by opening it', async () => {
      const editor = setup();
      editor.queue.trackServerRow(opened, REV_1, true);
      await writesOnce(editor, REV_1);
    });

    it('is written likewise after the tab took a newer revision of it', async () => {
      const editor = setup();
      editor.queue.trackServerRow(workflow('a', 'older'), REV_1);
      editor.queue.adopt(opened, REV_2, true);
      website.saveCloudWorkflow.mockResolvedValue({ updatedAt: REV_3 });
      await writesOnce(editor, REV_2);
    });

    it('is written likewise after the account was left and came back', async () => {
      const first = setup();
      first.queue.trackServerRow(opened, REV_1, true);
      const next = setup();
      next.queue.restore(first.queue.park(), [opened]);
      await writesOnce(next, REV_1);
    });

    it('is tried again after a write that failed', async () => {
      const { queue } = setup();
      queue.trackServerRow(opened, REV_1, true);
      website.saveCloudWorkflow.mockRejectedValueOnce(new Error('offline'));
      await expect(queue.saveNow(opened)).rejects.toThrow('offline');
      expect(queue.getStates().a).toEqual({ key: workflowSaveKey(opened), phase: 'error' });
      await queue.saveNow(opened);
      expect(website.saveCloudWorkflow).toHaveBeenCalledTimes(2);
      expect(queue.getStates()).toEqual({});
    });

    it('is not written again once the tab has read the row without such links', async () => {
      const { queue } = setup();
      queue.trackServerRow(opened, REV_1, true);
      queue.adopt(opened, REV_2);
      await queue.saveNow(opened);
      queue.trackServerRow(opened, REV_2);
      await queue.saveNow(opened);
      expect(website.saveCloudWorkflow).not.toHaveBeenCalled();
    });
  });

  describe('in conflict, and then bound to a room that holds the save it met', () => {
    const loaded = workflow('a');
    const session = row({ ...loaded, name: 'saved by the session' }, REV_2);
    const mine = { ...loaded, name: 'mine' };
    const both = { ...loaded, name: 'mine and the session\'s' };

    /** A tab that was refused: the session had saved the row at REV_2, which the tab did not hold. */
    async function refused() {
      const editor = setup();
      editor.queue.trackServerRow(loaded, REV_1);
      website.saveCloudWorkflow.mockRejectedValueOnce(new WebsiteApiError('Workflow changed since it was opened.', 409));
      website.getCloudWorkflow.mockResolvedValue(session);
      editor.queue.sync([mine], true);
      await settle(1200);
      expect(editor.documents.isConflicted('a')).toBe(true);
      website.saveCloudWorkflow.mockClear();
      website.getCloudWorkflow.mockClear();
      return editor;
    }

    it('goes on from the row: what it holds is sent, naming the session\'s revision', async () => {
      const { queue, documents } = await refused();
      website.saveCloudWorkflow.mockResolvedValueOnce({ updatedAt: REV_3 });
      await queue.settleWithRoom('a', REV_2);
      expect(documents.baseline('a')).toEqual({ savedKey: workflowSaveKey(session), updatedAt: REV_2, conflict: false, rebased: true });
      expect(queue.getStates()).toEqual({});

      queue.sync([both], true);
      await settle(1200);
      expect(website.saveCloudWorkflow).toHaveBeenCalledExactlyOnceWith(both, { ...CONTEXT, expectedUpdatedAt: REV_2 });
      expect(documents.baseline('a')).toEqual({ savedKey: workflowSaveKey(both), updatedAt: REV_3, conflict: false });
    });

    it('sends what it holds when the row has links the tab leaves out, though that is all that differs', async () => {
      const { queue, documents } = await refused();
      const link = { id: 'one', from: { node: 'n', output: 'out' } };
      website.getCloudWorkflow.mockResolvedValueOnce(row({ ...session, edges: [link] } as unknown as Workflow, REV_2));
      await queue.settleWithRoom('a', REV_2);
      const bound = normalizeWorkflow(session);
      expect(documents.savedKey('a')).not.toBe(workflowSaveKey(bound));

      queue.sync([bound], true);
      await settle(1200);
      expect(website.saveCloudWorkflow).toHaveBeenCalledExactlyOnceWith(bound, { ...CONTEXT, expectedUpdatedAt: REV_2 });
    });

    it('stays in conflict when the room names a save later than the row, which no true mark can', async () => {
      const { queue, documents } = await refused();
      await queue.settleWithRoom('a', REV_3);
      queue.sync([both], true);
      await settle(5000);
      expect(documents.isConflicted('a')).toBe(true);
      expect(website.saveCloudWorkflow).not.toHaveBeenCalled();
    });

    it('meets a save from outside that comes between the reading and the sending as a conflict, when it is alone in its room', async () => {
      const { queue, documents } = await refused();
      // The tab took the room's content.
      documents.noteRoomContent('a');
      await queue.settleWithRoom('a', REV_2);
      queue.sync([both], true);
      website.saveCloudWorkflow.mockRejectedValueOnce(new WebsiteApiError('Workflow changed since it was opened.', 409));
      website.getCloudWorkflow.mockResolvedValue(row({ ...loaded, name: 'from outside' }, REV_3));
      await settle(1200);
      expect(website.saveCloudWorkflow).toHaveBeenCalledTimes(1);
      expect(documents.isConflicted('a')).toBe(true);
      expect(queue.getStates().a).toEqual({ key: workflowSaveKey(both), phase: 'error', conflict: true });
    });

    it('stays in conflict when the row is at a later revision than the room, or cannot be read', async () => {
      const { queue, documents } = await refused();
      website.getCloudWorkflow.mockResolvedValueOnce(row({ ...loaded, name: 'from outside' }, REV_3));
      await queue.settleWithRoom('a', REV_2);
      expect(documents.isConflicted('a')).toBe(true);
      website.getCloudWorkflow.mockRejectedValueOnce(new WebsiteApiError('offline', 503));
      await queue.settleWithRoom('a', REV_2);
      expect(documents.isConflicted('a')).toBe(true);
      await queue.settleWithRoom('a', 'no revision at all');
      expect(documents.isConflicted('a')).toBe(true);
      expect(queue.getStates().a).toMatchObject({ phase: 'error', conflict: true });
      expect(website.saveCloudWorkflow).not.toHaveBeenCalled();
    });

    it('waits for a save under way, which is the one that ends as the conflict', async () => {
      const { queue, documents } = setup();
      queue.trackServerRow(loaded, REV_1);
      const slow = deferred<{ updatedAt: string }>();
      website.saveCloudWorkflow.mockReturnValueOnce(slow.promise);
      website.getCloudWorkflow.mockResolvedValue(session);
      queue.sync([mine], true);
      await settle(1200);
      const settled = queue.settleWithRoom('a', REV_2);
      await settle();
      expect(website.getCloudWorkflow).not.toHaveBeenCalled();

      slow.reject(new WebsiteApiError('Workflow changed since it was opened.', 409));
      await settled;
      expect(documents.isConflicted('a')).toBe(false);
      expect(documents.updatedAt('a')).toBe(REV_2);
      expect(queue.getStates()).toEqual({});
    });

    it('leaves alone what the person has settled while the row was read', async () => {
      const { queue, documents } = await refused();
      const reading = deferred<Workflow>();
      website.getCloudWorkflow.mockReturnValueOnce(reading.promise);
      const settled = queue.settleWithRoom('a', REV_3);
      await settle();
      // Load latest, which finds a revision newer than the one being read.
      const latest = normalizeWorkflow(row({ ...loaded, name: 'latest' }, REV_3));
      queue.adopt(latest, REV_3);
      reading.resolve(session);
      await settled;
      expect(documents.baseline('a')).toEqual({ savedKey: workflowSaveKey(latest), updatedAt: REV_3, conflict: false });
    });

    it('reads nothing for a tab that is not in conflict, has no row, or belongs to an account that was left', async () => {
      const { queue } = setup();
      queue.trackServerRow(loaded, REV_1);
      await queue.settleWithRoom('a', REV_2);
      await queue.settleWithRoom('draft', REV_2);
      expect(website.getCloudWorkflow).not.toHaveBeenCalled();

      const left = await refused();
      left.switchScope('user-b.team-b');
      await left.queue.settleWithRoom('a', REV_2);
      expect(website.getCloudWorkflow).not.toHaveBeenCalled();
      expect(left.documents.isConflicted('a')).toBe(true);
    });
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

  it('holds the saves of a live shared session to a revision like any other', async () => {
    const { queue, documents } = setup();
    const loaded = workflow('a');
    queue.trackServerRow(loaded, REV_1);
    queue.setShared('a');
    queue.sync([{ ...loaded, name: 'merged' }], true);
    await settle(1200);
    expect(website.saveCloudWorkflow.mock.calls[0][1]).toEqual({ ...CONTEXT, expectedUpdatedAt: REV_1 });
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

  it('writes nothing and changes nothing while the editor is at another account, also for requests already on their way', async () => {
    const { queue, documents, host, switchScope } = setup();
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

    switchScope('user-b.team-b');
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

  describe('a refused save of a tab that took content from a room', () => {
    const node = (id: string, threads = 4) => ({ id, type: 'bwa_mem', position: [0, 0] as [number, number], params: { threads } });
    const loaded = { ...workflow('a'), nodes: [node('x'), node('y')] };
    const mine = { ...loaded, nodes: [node('x', 8), node('y')] };

    /** The tab's save is refused once; the row is then read as `theirs`, and a second save is stored. */
    function refusedFor(theirs: Workflow, shared: boolean) {
      const tab = setup();
      tab.queue.trackServerRow(loaded, REV_1);
      if (shared) tab.queue.setShared('a');
      else tab.documents.noteRoomContent('a');
      website.saveCloudWorkflow.mockReset()
        .mockRejectedValueOnce(new WebsiteApiError('Workflow changed since it was opened.', 409))
        .mockResolvedValue({ updatedAt: REV_3 });
      website.getCloudWorkflow.mockResolvedValue(row(theirs, REV_2));
      return tab;
    }
    const outside = { ...loaded, nodes: [node('x'), node('y', 64)] };
    const sentAgain = () => website.saveCloudWorkflow.mock.calls.slice(1).map(call => call[1].expectedUpdatedAt);

    it('alone, a row later than the room\'s stamp: a conflict, and nothing is sent again', async () => {
      const { queue, documents } = refusedFor(outside, false);
      documents.noteRoomStamp('a', REV_1);
      queue.sync([mine], true);
      await settle(1200);
      expect(documents.isConflicted('a')).toBe(true);
      expect(documents.updatedAt('a')).toBe(REV_1);
      expect(sentAgain()).toEqual([]);
    });

    it.each([[false], [true]])('a row at the stamp\'s revision is the room\'s save: the tab goes on from it and its save is sent again (in a live room: %s)', async shared => {
      const { queue, documents } = refusedFor(outside, shared);
      documents.noteRoomStamp('a', REV_2);
      queue.sync([mine], true);
      await settle(1200);
      expect(sentAgain()).toEqual([REV_2]);
      expect(website.getCloudWorkflow).toHaveBeenCalledTimes(1);
      expect(documents.isConflicted('a')).toBe(false);
      expect(documents.baseline('a')).toEqual({ savedKey: workflowSaveKey(mine), updatedAt: REV_3, conflict: false });
    });

    it('in a live room, a stamp that arrives 300 ms after the refusal: sent again, once, against the row as it is by then', async () => {
      const { queue, documents } = refusedFor(outside, true);
      queue.sync([mine], true);
      await settle(1200);
      expect(sentAgain()).toEqual([]);
      await settle(300);
      documents.noteRoomStamp('a', REV_2);
      await settle(200);
      expect(sentAgain()).toEqual([REV_2]);
      expect(website.getCloudWorkflow).toHaveBeenCalledTimes(2);
      expect(documents.isConflicted('a')).toBe(false);
    });

    it('in a live room, a row that was saved again while the stamp was waited for: the save names the newer revision', async () => {
      const { queue, documents } = refusedFor(outside, true);
      queue.sync([mine], true);
      await settle(1200);
      // A second colleague saves meanwhile, and both stamps arrive.
      website.getCloudWorkflow.mockResolvedValue(row({ ...outside, name: 'again' }, REV_3));
      website.saveCloudWorkflow.mockResolvedValue({ updatedAt: '2026-11-19T10:12:00.000Z' });
      documents.noteRoomStamp('a', REV_3);
      await settle(200);
      expect(sentAgain()).toEqual([REV_3]);
      expect(documents.isConflicted('a')).toBe(false);
    });

    it('in a live room, each newer row gets the whole wait for its stamp: a stamp that comes late, then a row saved again whose stamp takes another second', async () => {
      const { queue, documents } = refusedFor(outside, true);
      queue.sync([mine], true);
      await settle(1200);
      // The first colleague's stamp takes 1.5 s, and a second colleague has saved by then.
      await settle(1500);
      website.getCloudWorkflow.mockResolvedValue(row({ ...outside, name: 'again' }, REV_3));
      website.saveCloudWorkflow.mockResolvedValue({ updatedAt: '2026-11-19T10:12:00.000Z' });
      documents.noteRoomStamp('a', REV_2);
      // The second stamp arrives 1 s later: 2.5 s after the refusal, 1 s after the row it names was first read.
      await settle(1000);
      expect(documents.isConflicted('a')).toBe(false);
      expect(sentAgain()).toEqual([]);
      documents.noteRoomStamp('a', REV_3);
      await settle(200);
      expect(sentAgain()).toEqual([REV_3]);
      expect(documents.isConflicted('a')).toBe(false);
      expect(queue.getStates().a).toBeUndefined();
      expect(documents.baseline('a')).toEqual({ savedKey: workflowSaveKey(mine), updatedAt: '2026-11-19T10:12:00.000Z', conflict: false });
    });

    it('in a live room, a newer row whose stamp does not come within its own wait: a conflict', async () => {
      const { queue, documents } = refusedFor(outside, true);
      queue.sync([mine], true);
      await settle(1200 + 1500);
      website.getCloudWorkflow.mockResolvedValue(row({ ...outside, name: 'again' }, REV_3));
      documents.noteRoomStamp('a', REV_2);
      await settle(100 + STAMP_WAIT_MS - 200);
      expect(documents.isConflicted('a')).toBe(false);
      await settle(400);
      expect(documents.isConflicted('a')).toBe(true);
      expect(sentAgain()).toEqual([]);
    });

    describe('a stamp that comes while the row is read again', () => {
      /** The stamp of the refusing save has come, `late` ms after the refusal, and the row's second reading is on its way. */
      async function readingAgain(late = 0) {
        const tab = refusedFor(outside, true);
        tab.queue.sync([mine], true);
        await settle(1200 + late);
        const answer = deferred<Workflow>();
        website.getCloudWorkflow.mockReturnValueOnce(answer.promise);
        tab.documents.noteRoomStamp('a', REV_2);
        await settle(100);
        expect(website.getCloudWorkflow).toHaveBeenCalledTimes(2);
        return { ...tab, answer };
      }

      it('of a save made since the answer set out: the row is read once more, and the save names that revision', async () => {
        const { documents, answer } = await readingAgain();
        // A second colleague saves, and their stamp is here before the answer, which still shows the row as it was.
        website.getCloudWorkflow.mockResolvedValue(row({ ...outside, name: 'again' }, REV_3));
        website.saveCloudWorkflow.mockResolvedValue({ updatedAt: '2026-11-19T10:12:00.000Z' });
        documents.noteRoomStamp('a', REV_3);
        answer.resolve(row(outside, REV_2));
        await settle();
        expect(documents.isConflicted('a')).toBe(false);
        expect(website.getCloudWorkflow).toHaveBeenCalledTimes(3);
        expect(sentAgain()).toEqual([REV_3]);
        expect(documents.baseline('a')).toEqual({ savedKey: workflowSaveKey(mine), updatedAt: '2026-11-19T10:12:00.000Z', conflict: false });
      });

      it('made up, later than any save: the row read after it is still behind it, a conflict', async () => {
        const { documents, answer } = await readingAgain();
        documents.noteRoomStamp('a', '2099-01-01T00:00:00.000Z');
        answer.resolve(row(outside, REV_2));
        await settle();
        expect(documents.isConflicted('a')).toBe(true);
        expect(website.getCloudWorkflow).toHaveBeenCalledTimes(3);
        expect(sentAgain()).toEqual([]);
      });

      it('an older one in its place (two colleagues stamped at once): the same row gets no new wait, and is the room\'s once its stamp is back', async () => {
        const { documents, answer } = await readingAgain();
        documents.noteRoomStamp('a', REV_1);
        answer.resolve(row(outside, REV_2));
        await settle(500);
        expect(documents.isConflicted('a')).toBe(false);
        expect(sentAgain()).toEqual([]);
        documents.noteRoomStamp('a', REV_2);
        await settle(200);
        expect(sentAgain()).toEqual([REV_2]);
        expect(documents.isConflicted('a')).toBe(false);
      });

      it('an older one in its place that stays: a conflict when the time of that row is over, counted from its first reading', async () => {
        const { documents, answer } = await readingAgain(1500);
        documents.noteRoomStamp('a', REV_1);
        answer.resolve(row(outside, REV_2));
        // The row was first read 1.6 s ago.
        await settle(STAMP_WAIT_MS - 1600 - 200);
        expect(documents.isConflicted('a')).toBe(false);
        await settle(400);
        expect(documents.isConflicted('a')).toBe(true);
        expect(sentAgain()).toEqual([]);
      });
    });

    it('in a live room, a stamp later than any save that comes during the wait: a conflict at the next reading of the row', async () => {
      const { queue, documents } = refusedFor(outside, true);
      queue.sync([mine], true);
      await settle(1200);
      documents.noteRoomStamp('a', '2099-01-01T00:00:00.000Z');
      await settle(200);
      expect(documents.isConflicted('a')).toBe(true);
      expect(website.getCloudWorkflow).toHaveBeenCalledTimes(2);
      expect(sentAgain()).toEqual([]);
    });

    it.each([[false], [true]])('a stamp later than the row as it is read again names no save of the row: a conflict (in a live room: %s)', async shared => {
      const { queue, documents } = refusedFor(outside, shared);
      documents.noteRoomStamp('a', '2099-01-01T00:00:00.000Z');
      queue.sync([mine], true);
      await settle(1200);
      expect(website.getCloudWorkflow).toHaveBeenCalledTimes(2);
      expect(documents.isConflicted('a')).toBe(true);
      expect(sentAgain()).toEqual([]);
    });

    it('leaving a room whose stamp is later than the row just read: the row is not taken for the room\'s', async () => {
      const { queue, documents } = setup();
      queue.trackServerRow(loaded, REV_1);
      queue.setShared('a');
      documents.noteRoomStamp('a', '2099-01-01T00:00:00.000Z');
      website.getCloudWorkflow.mockResolvedValue(row(outside, REV_2));
      queue.setShared(null);
      await settle();
      expect(documents.isRoomFed('a')).toBe(true);

      website.saveCloudWorkflow.mockReset().mockRejectedValue(new WebsiteApiError('Workflow changed since it was opened.', 409));
      queue.sync([mine], true);
      await settle(1200);
      expect(documents.isConflicted('a')).toBe(true);
      expect(website.saveCloudWorkflow).toHaveBeenCalledTimes(1);
    });

    it('in a live room, no stamp within the wait: a conflict (LIVE_ROOM_WINS is off)', async () => {
      expect(LIVE_ROOM_WINS).toBe(false);
      const { queue, documents } = refusedFor(outside, true);
      queue.sync([mine], true);
      await settle(1200 + STAMP_WAIT_MS - 200);
      expect(documents.isConflicted('a')).toBe(false);
      await settle(400);
      expect(documents.isConflicted('a')).toBe(true);
      expect(sentAgain()).toEqual([]);
      expect(queue.getStates().a).toMatchObject({ phase: 'error', conflict: true });
    });

    it('in a live room with LIVE_ROOM_WINS on, every row is the room\'s: sent again at once, without a stamp', async () => {
      CloudSaveQueue.liveRoomWins = true;
      try {
        const { queue, documents } = refusedFor(outside, true);
        queue.sync([mine], true);
        await settle(1200);
        expect(sentAgain()).toEqual([REV_2]);
        expect(documents.isConflicted('a')).toBe(false);
      } finally {
        CloudSaveQueue.liveRoomWins = LIVE_ROOM_WINS;
      }
    });

    it.each([[false], [true]])('without a stamp, a row whose change the tab already holds: sent again at once (in a live room: %s)', async shared => {
      // A colleague changed y, the room handed it to this tab, and they saved and left before their stamp was written.
      const theirs = { ...loaded, nodes: [node('x'), node('y', 64)] };
      const { queue, documents } = refusedFor(theirs, shared);
      queue.sync([{ ...loaded, nodes: [node('x', 8), node('y', 64)] }], true);
      await settle(1200);
      expect(sentAgain()).toEqual([REV_2]);
      expect(website.getCloudWorkflow).toHaveBeenCalledTimes(1);
      expect(documents.isConflicted('a')).toBe(false);
    });

    it('without a stamp, a row with one more change that the tab lacks: a conflict', async () => {
      const theirs = { ...loaded, nodes: [node('x'), node('y', 64), node('z')] };
      const { queue, documents } = refusedFor(theirs, false);
      queue.sync([{ ...loaded, nodes: [node('x', 8), node('y', 64)] }], true);
      await settle(1200);
      expect(documents.isConflicted('a')).toBe(true);
      expect(sentAgain()).toEqual([]);
    });

    it('a tab at a revision from before the stamp it knows: a conflict although the row holds what the tab last saved', async () => {
      // The tab took a room saved at REV_2; somebody outside then put the row back to what this tab had loaded.
      const { queue, documents } = refusedFor(loaded, false);
      website.getCloudWorkflow.mockResolvedValue(row(loaded, REV_3));
      documents.noteRoomStamp('a', REV_2);
      queue.sync([mine], true);
      await settle(1200);
      expect(documents.isConflicted('a')).toBe(true);
      expect(sentAgain()).toEqual([]);
    });

    it('a tab that never took anything from a room goes on from a row that holds what it last saved, as before', async () => {
      const { queue, documents } = setup();
      queue.trackServerRow(loaded, REV_1);
      website.saveCloudWorkflow.mockReset()
        .mockRejectedValueOnce(new WebsiteApiError('Workflow changed since it was opened.', 409))
        .mockResolvedValue({ updatedAt: REV_3 });
      website.getCloudWorkflow.mockResolvedValue(row(loaded, REV_2));
      queue.sync([mine], true);
      await settle(1200);
      expect(sentAgain()).toEqual([REV_2]);
      expect(documents.isConflicted('a')).toBe(false);
    });

    it('leaving a room whose stamp does not cover the row: the row is not taken for the room\'s, and the tab\'s next save is judged anew', async () => {
      const { queue, documents } = setup();
      queue.trackServerRow(loaded, REV_1);
      queue.setShared('a');
      documents.noteRoomStamp('a', REV_1);
      website.getCloudWorkflow.mockResolvedValue(row(outside, REV_2));
      queue.setShared(null);
      await settle();
      expect(documents.isRoomFed('a')).toBe(true);
      expect(documents.updatedAt('a')).toBe(REV_1);

      website.saveCloudWorkflow.mockReset().mockRejectedValue(new WebsiteApiError('Workflow changed since it was opened.', 409));
      queue.sync([mine], true);
      await settle(1200);
      expect(documents.isConflicted('a')).toBe(true);
      expect(website.saveCloudWorkflow).toHaveBeenCalledTimes(1);
    });

    it('leaving a room with an edit that is not saved yet keeps the tab marked, so a colleague\'s save of what the tab holds is no conflict', async () => {
      const { queue, documents } = setup();
      queue.trackServerRow(loaded, REV_1);
      queue.setShared('a');
      documents.noteRoomStamp('a', REV_1);
      // The colleague's edit is in the tab, and a change of this person's own.
      const tab = { ...loaded, nodes: [node('x', 8), node('y', 64)] };
      queue.sync([tab], true);
      website.getCloudWorkflow.mockResolvedValue(row(loaded, REV_1));
      queue.setShared(null);
      await settle();
      expect(documents.isRoomFed('a')).toBe(true);

      // The colleague, who has left, saves their edit first.
      website.saveCloudWorkflow.mockReset()
        .mockRejectedValueOnce(new WebsiteApiError('Workflow changed since it was opened.', 409))
        .mockResolvedValue({ updatedAt: REV_3 });
      website.getCloudWorkflow.mockResolvedValue(row({ ...loaded, nodes: [node('x'), node('y', 64)] }, REV_2));
      await settle(1200);
      expect(sentAgain()).toEqual([REV_2]);
      expect(documents.isConflicted('a')).toBe(false);
      expect(documents.isRoomFed('a')).toBe(false);
    });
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
