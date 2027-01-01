import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { WorkflowRow } from '@bionodulo/contract';
import type { Workflow } from '../../types';

const website = vi.hoisted(() => ({ getWorkflowPulse: vi.fn(), getCloudWorkflow: vi.fn(), saveCloudWorkflow: vi.fn() }));
vi.mock('../../api/website', async importOriginal => ({ ...(await importOriginal<typeof import('../../api/website')>()), ...website }));
const audit = vi.hoisted(() => ({ read: vi.fn() }));
vi.mock('../auditLog/auditStores', () => ({ auditOf: () => audit }));
const canvas = vi.hoisted(() => ({ gesture: false }));
vi.mock('../../components/canvas/hooks/canvasResizeWatch', () => ({ canvasGesture: () => canvas.gesture }));
vi.mock('../../state/logging', () => ({ logError: vi.fn() }));

import { rowToWorkflow, WebsiteApiError, workflowDefinition } from '../../api/website';
import { startTitleEdit, editingTitleAtom } from '../../components/canvas/InlineTitle';
import { installMcpRuntime, type McpCloudRuntime } from '../../mcp/runtime';
import { popDialog, pushDialog } from '../../state/dialogStack';
import { logError } from '../../state/logging';
import { dismissAllNotifications, getNotificationsSnapshot } from '../../state/notifications';
import { runSubmittingAtom } from '../../state/runAtoms';
import { activeModalAtom } from '../modals/modalRegistry';
import type { WorkflowAuditEntry } from '../auditLog/auditEntries';
import { CloudSaveQueue } from './cloudSaveQueue';
import { workflowDocuments } from './documents';
import { ASK_MS, followSaved, QUIET_AFTER_MS, QUIET_ASK_MS, STOP_AFTER_MS } from './followSaved';
import { normalizeWorkflow, type OpenWorkflow } from './openWorkflow';

const START = Date.parse('2027-01-01T08:00:00.000Z');
const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const store = getDefaultStore();
const workflow = (name: string): OpenWorkflow => normalizeWorkflow({
  id: 'wf', version: '2.0', app: 'bionodulo', name, description: '',
  nodes: [{ id: 'n1', type: 'bwa_mem', position: [0, 0], params: {} }], edges: [], outputs: {}, parameters: [],
});

let hidden = false;
let stops: Array<() => void> = [];
beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(START);
  vi.resetAllMocks();
  workflowDocuments.reset();
  dismissAllNotifications();
  hidden = false;
  canvas.gesture = false;
  vi.spyOn(document, 'hidden', 'get').mockImplementation(() => hidden);
});
afterEach(() => {
  for (const stop of stops.splice(0)) stop();
  installMcpRuntime(undefined);
  store.set(activeModalAtom, null);
  popDialog('left-open');
  document.body.innerHTML = '';
  vi.useRealTimers();
});

const wait = (ms: number) => vi.advanceTimersByTimeAsync(ms);
const notices = () => getNotificationsSnapshot().map(notice => notice.title);

/** One open tab, and the website it is saved at. */
function editor({ chat = false, serverBacked = true } = {}) {
  let clock = START;
  const stored = (wf: Workflow): WorkflowRow => ({
    id: 'wf', name: wf.name, description: null, updatedAt: new Date(clock).toISOString(),
    definition: JSON.parse(JSON.stringify(workflowDefinition(wf))) as WorkflowRow['definition'],
  });
  let row = stored(workflow('Loaded'));
  let lastRunAt: string | null = null;
  let open = workflow('Loaded');
  let entries: Array<Partial<WorkflowAuditEntry>> = [];
  const queue = new CloudSaveQueue('user.team', { expectedUserId: 'user', expectedTeamId: 'team' }, {
    documents: workflowDocuments, isMounted: () => true, currentScope: () => 'user.team', setRequestId: vi.fn(), onCreated: vi.fn(),
  });
  if (serverBacked) queue.trackServerRow(open, row.updatedAt);
  website.getWorkflowPulse.mockImplementation(async () => ({ updatedAt: row.updatedAt, lastRunAt }));
  website.getCloudWorkflow.mockImplementation(async () => rowToWorkflow(structuredClone(row)));
  const readWorkflow = vi.fn(async () => structuredClone(row));
  audit.read.mockImplementation(async () => ({ entries, next: null }));
  if (chat) installMcpRuntime({ readWorkflow } as unknown as McpCloudRuntime);
  const adopt = vi.fn((taken: Workflow, revision?: string) => { open = normalizeWorkflow(taken); queue.adopt(open, revision); });
  const readRuns = vi.fn(async () => true);
  const follow = () => {
    const stop = followSaved({ id: 'wf', queue, adopt, tab: () => open, readRuns });
    stops.push(stop);
    return stop;
  };
  const back = async () => {
    hidden = false;
    document.dispatchEvent(new Event('visibilitychange'));
    window.dispatchEvent(new Event('focus'));
    await wait(0);
  };
  return {
    queue, adopt, readRuns, readWorkflow, follow, back,
    open: () => open,
    /** What the person types, before it is saved. */
    edit: (name: string) => { open = { ...open, name }; },
    saveElsewhere: (name: string, by?: Partial<WorkflowAuditEntry>) => {
      clock = Date.now();
      row = stored({ ...workflow(name) });
      if (by) entries = [{ action: 'update', at: new Date(clock + 20).toISOString(), person: 'Ana', mine: false, app: null, assistant: false, notes: [], ...by }, ...entries];
      return row.updatedAt!;
    },
    startRunElsewhere: () => { lastRunAt = new Date(Date.now()).toISOString(); },
    asked: () => website.getWorkflowPulse.mock.calls.length,
    rowsRead: () => website.getCloudWorkflow.mock.calls.length + readWorkflow.mock.calls.length,
  };
}
const CHATGPT = { app: 'ChatGPT', assistant: true, mine: true };

describe('when it asks', () => {
  it('asks at once and every eight seconds, and reads nothing while nothing moved', async () => {
    const host = editor();
    host.follow();
    await wait(0);
    expect(host.asked()).toBe(1);
    await wait(3 * ASK_MS);
    expect(host.asked()).toBe(4);
    expect(host.rowsRead()).toBe(0);
    expect(audit.read).not.toHaveBeenCalled();
    // The first answer says nothing of what was there before it.
    expect(host.readRuns).toHaveBeenCalledOnce();
  });

  it('asks nothing while the page is hidden, and once when it is seen again', async () => {
    const host = editor();
    host.follow();
    await wait(0);
    hidden = true;
    document.dispatchEvent(new Event('visibilitychange'));
    await wait(HOUR);
    expect(host.asked()).toBe(1);
    await host.back();
    expect(host.asked()).toBe(2);
  });

  it('asks more seldom after ten quiet minutes, and after an hour of that not at all, until somebody is there', async () => {
    const host = editor();
    host.follow();
    await wait(QUIET_AFTER_MS);
    const before = host.asked();
    await wait(10 * QUIET_ASK_MS);
    expect(host.asked() - before).toBeLessThanOrEqual(11);
    await wait(STOP_AFTER_MS);
    const quiet = host.asked();
    await wait(HOUR);
    expect(host.asked()).toBe(quiet);
    window.dispatchEvent(new Event('pointerdown'));
    window.dispatchEvent(new Event('keydown'));
    await wait(0);
    expect(host.asked()).toBe(quiet + 1);
    await wait(ASK_MS);
    expect(host.asked()).toBe(quiet + 2);
  });

  it('goes on in a chat while the view is visible: who types to the assistant touches nothing here', async () => {
    const host = editor({ chat: true });
    host.follow();
    await wait(STOP_AFTER_MS + HOUR);
    const before = host.asked();
    await wait(HOUR);
    expect(host.asked() - before).toBe(HOUR / QUIET_ASK_MS);
    host.saveElsewhere('From the conversation', CHATGPT);
    host.startRunElsewhere();
    const runs = host.readRuns.mock.calls.length;
    await wait(QUIET_ASK_MS);
    expect(host.open().name).toBe('From the conversation');
    expect(host.readRuns.mock.calls.length).toBe(runs + 1);
  });

  it('asks more seldom, and then no more, also while a newer state waits behind a dialog that was left open', async () => {
    const host = editor();
    host.follow();
    await wait(1_000);
    pushDialog('left-open');
    host.saveElsewhere('Theirs', CHATGPT);
    await wait(12 * HOUR);
    // 10 minutes of every 8 seconds and an hour of every 30.
    expect(host.asked()).toBeLessThan(200);
    const asked = host.asked();
    await wait(HOUR);
    expect(host.asked()).toBe(asked);
    window.dispatchEvent(new Event('pointerdown'));
    popDialog('left-open');
    await wait(1_000);
    expect(host.open().name).toBe('Theirs');
  });

  it('asks one question at a time', async () => {
    const host = editor();
    let answer!: (pulse: unknown) => void;
    website.getWorkflowPulse.mockReturnValueOnce(new Promise(resolve => { answer = resolve; }));
    host.follow();
    await wait(0);
    await host.back();
    await wait(MINUTE);
    expect(host.asked()).toBe(1);
    answer({ updatedAt: new Date(START).toISOString(), lastRunAt: null });
    await wait(ASK_MS);
    expect(host.asked()).toBe(2);
  });

  it('waits longer after each refusal, also when the person comes back, and says nothing', async () => {
    const host = editor();
    website.getWorkflowPulse.mockRejectedValue(new WebsiteApiError('Too many requests', 429));
    host.follow();
    await wait(0);
    await wait(15_000);
    await host.back();
    expect(host.asked()).toBe(1);
    await wait(1_000);
    expect(host.asked()).toBe(2);
    await wait(31_000);
    expect(host.asked()).toBe(2);
    await wait(1_000);
    expect(host.asked()).toBe(3);
    expect(notices()).toEqual([]);
    expect(logError).toHaveBeenCalledOnce();
  });

  it('asks once more about a workflow that is said to be gone when somebody is there, and then ends', async () => {
    const host = editor();
    website.getWorkflowPulse.mockRejectedValue(new WebsiteApiError('Workflow not found', 404));
    host.follow();
    await wait(HOUR);
    expect(host.asked()).toBe(1);
    await host.back();
    expect(host.asked()).toBe(2);
    await wait(HOUR);
    await host.back();
    window.dispatchEvent(new Event('pointerdown'));
    await wait(MINUTE);
    expect(host.asked()).toBe(2);
    // The runs of the team are still looked for when the person comes back.
    expect(host.readRuns).toHaveBeenCalledTimes(2);
  });

  it.each([
    ['comes back', (host: ReturnType<typeof editor>) => host.back()],
    ['touches the editor', async () => { window.dispatchEvent(new Event('pointerdown')); await wait(0); }],
  ])('goes on after a 404 that was wrong, once the person %s', async (_what, there) => {
    const host = editor();
    host.follow();
    await wait(1_000);
    for (const name of ['Theirs', 'Theirs, later']) {
      website.getWorkflowPulse.mockRejectedValueOnce(new WebsiteApiError('Workflow not found', 404));
      await wait(ASK_MS);
      host.saveElsewhere(name, CHATGPT);
      await wait(MINUTE);
      expect(host.open().name).not.toBe(name);
      await there(host);
      expect(host.open().name).toBe(name);
    }
  });

  it('asks nothing for a draft, and in a live session with others', async () => {
    const draft = editor({ serverBacked: false });
    draft.follow();
    await wait(MINUTE);
    expect(draft.asked()).toBe(0);
    expect(draft.readRuns).not.toHaveBeenCalled();
    stops.splice(0).forEach(stop => stop());

    const shared = editor();
    workflowDocuments.setShared('wf');
    shared.follow();
    await wait(MINUTE);
    expect(shared.asked()).toBe(0);
    workflowDocuments.setShared(null);
    await wait(ASK_MS);
    expect(shared.asked()).toBe(1);
  });

  it('stops with its tab, also while an answer is on its way', async () => {
    const host = editor();
    const stop = host.follow();
    host.saveElsewhere('Theirs', CHATGPT);
    stop();
    await host.back();
    await wait(HOUR);
    expect(host.asked()).toBe(0);
    expect(host.adopt).not.toHaveBeenCalled();
  });
});

describe('a newer state of the workflow', () => {
  it('is taken over by a tab without unsaved changes, and the notice says who it was and leads to the audit log', async () => {
    const host = editor();
    host.follow();
    await wait(1_000);
    const revision = host.saveElsewhere('From ChatGPT', CHATGPT);
    await wait(ASK_MS);
    expect(host.open().name).toBe('From ChatGPT');
    expect(host.queue.revision('wf')).toBe(revision);
    expect([host.rowsRead(), audit.read.mock.calls.length]).toEqual([1, 1]);
    expect(notices()).toEqual(['ChatGPT changed this workflow']);
    getNotificationsSnapshot()[0].actions[0].onClick('workflow-changed');
    expect(store.get(activeModalAtom)?.id).toBe('audit');
  });

  it.each([
    [{}, 'Ana changed this workflow'],
    [{ assistant: true }, 'Ana changed this workflow'],
    [{ mine: true, person: 'Me' }, 'You changed this workflow in another window'],
    [{ app: 'Claude', assistant: true }, 'Claude changed this workflow'],
    [{ person: null }, 'This workflow was changed elsewhere'],
    // Of an older change: the log does not have this one.
    [{ at: new Date(START - MINUTE).toISOString() }, 'This workflow was changed elsewhere'],
    [{ action: 'run_submit' as const }, 'This workflow was changed elsewhere'],
  ])('names whoever did %j', async (by, title) => {
    const host = editor();
    host.follow();
    await wait(MINUTE);
    host.saveElsewhere('Theirs', by);
    await wait(ASK_MS);
    expect(notices()).toEqual([title]);
  });

  it.each<[string, Array<Partial<WorkflowAuditEntry> | undefined>, string]>([
    ['one person, twice', [{ person: 'Ann' }, { person: 'Ann' }], 'Ann changed this workflow'],
    ['two', [{ person: 'Ann' }, CHATGPT], 'Ann and ChatGPT changed this workflow'],
    ['somebody else and this person', [{ person: 'Ann' }, { mine: true }], 'Ann changed this workflow'],
    ['two, of whom one is not known', [{ person: 'Ann' }, { person: null }], 'This workflow was changed elsewhere'],
    ['two, and the log does not have the last one yet', [{ person: 'Ann' }, undefined], 'This workflow was changed elsewhere'],
  ])('names everybody who saved it since the state the tab held: %s', async (_what, saves, title) => {
    const host = editor();
    host.saveElsewhere('Loaded', { person: 'Of the state the tab holds' });
    host.follow();
    await wait(MINUTE);
    hidden = true;
    document.dispatchEvent(new Event('visibilitychange'));
    for (const [index, by] of saves.entries()) {
      host.saveElsewhere(`Change ${index}`, by);
      await wait(400);
    }
    await host.back();
    expect(host.open().name).toBe('Change 1');
    expect(notices()).toEqual([title]);
  });

  it('is taken over without a name when nobody can say who it was', async () => {
    const host = editor();
    audit.read.mockRejectedValue(new Error('offline'));
    host.follow();
    host.saveElsewhere('Theirs');
    await wait(1_000);
    host.saveElsewhere('Theirs, later');
    await wait(ASK_MS);
    expect(host.open().name).toBe('Theirs, later');
    expect(notices()).toEqual(['This workflow was changed elsewhere']);
  });

  it('updates the one notice, which goes with the tab', async () => {
    const host = editor();
    const stop = host.follow();
    await wait(1_000);
    host.saveElsewhere('One', CHATGPT);
    await wait(ASK_MS);
    host.saveElsewhere('Two', {});
    await wait(ASK_MS);
    expect(host.open().name).toBe('Two');
    expect(notices()).toEqual(['Ana changed this workflow']);
    stop();
    expect(notices()).toEqual([]);
  });

  it('is read through the chat as it is stored, without a notice', async () => {
    const host = editor({ chat: true });
    host.follow();
    await wait(1_000);
    host.saveElsewhere('From the conversation', CHATGPT);
    await wait(ASK_MS);
    expect(host.open().name).toBe('From the conversation');
    expect(host.readWorkflow).toHaveBeenCalledOnce();
    expect(website.getCloudWorkflow).not.toHaveBeenCalled();
    expect(notices()).toEqual([]);
  });

  it('leaves unsaved changes where they are, as a conflict that is met once', async () => {
    const host = editor();
    const met = vi.spyOn(host.queue, 'meetNewerRow');
    host.follow();
    await wait(1_000);
    host.edit('Mine');
    host.saveElsewhere('Theirs', CHATGPT);
    await wait(5 * ASK_MS);
    expect(host.open().name).toBe('Mine');
    expect(host.queue.getStates().wf).toMatchObject({ phase: 'error', conflict: true });
    expect(met).toHaveBeenCalledOnce();
    expect(host.rowsRead()).toBe(1);
    expect(audit.read).not.toHaveBeenCalled();
    expect(notices()).toEqual([]);
    // An Undo, to look at what was there before: the person was asked and has not answered.
    host.edit('Loaded');
    expect(host.queue.isDirty(host.open())).toBe(false);
    await wait(5 * ASK_MS);
    expect(host.adopt).not.toHaveBeenCalled();
    expect(host.queue.getStates().wf).toMatchObject({ conflict: true });
  });

  it('is handed over as a change that is not this person\'s', async () => {
    const host = editor();
    host.follow();
    await wait(1_000);
    const revision = host.saveElsewhere('Theirs', CHATGPT);
    await wait(ASK_MS);
    expect(host.adopt).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ name: 'Theirs' }), revision, true);
  });
});

describe('never under the person\'s hands', () => {
  const busy: Array<[string, () => void, () => void]> = [
    ['a step is dragged or a link drawn', () => { canvas.gesture = true; }, () => { canvas.gesture = false; }],
    ['a typed value is not taken over by its step', () => { document.body.innerHTML = '<label data-pending=""><input></label>'; document.querySelector('input')!.focus(); }, () => { document.body.innerHTML = ''; }],
    ['a title is being typed', () => startTitleEdit('n1'), () => store.set(editingTitleAtom, null)],
    ['a dialog is open', () => pushDialog('sheet'), () => popDialog('sheet')],
    ['a run is being sent', () => store.set(runSubmittingAtom, true), () => store.set(runSubmittingAtom, false)],
  ];
  it.each(busy)('waits while %s, and takes the newer state a moment later', async (_what, begin, end) => {
    const host = editor();
    host.follow();
    await wait(1_000);
    begin();
    host.saveElsewhere('Theirs', CHATGPT);
    await wait(4 * ASK_MS);
    expect(host.open().name).toBe('Loaded');
    expect(host.rowsRead()).toBe(0);
    // It goes on asking as often as ever, not with every look at the hands.
    expect(host.asked()).toBe(5);
    end();
    await wait(1_000);
    expect(host.open().name).toBe('Theirs');
  });

  it('does not wait for a text that is no value and was left in its field, which says so itself', async () => {
    const host = editor();
    host.follow();
    await wait(1_000);
    document.body.innerHTML = '<label data-pending=""><input value="abc"></label>';
    host.saveElsewhere('Theirs', CHATGPT);
    await wait(ASK_MS);
    expect(host.open().name).toBe('Theirs');
  });

  it('waits also when they began while the answer was on its way', async () => {
    const host = editor();
    host.follow();
    await wait(1_000);
    host.saveElsewhere('Theirs', CHATGPT);
    audit.read.mockImplementationOnce(async () => { canvas.gesture = true; return { entries: [], next: null }; });
    await wait(2 * ASK_MS);
    expect(host.adopt).not.toHaveBeenCalled();
    canvas.gesture = false;
    await wait(1_000);
    expect(host.open().name).toBe('Theirs');
  });

  it('meets as a conflict what was typed meanwhile', async () => {
    const host = editor();
    host.follow();
    await wait(1_000);
    host.saveElsewhere('Theirs', CHATGPT);
    audit.read.mockImplementationOnce(async () => { host.edit('Typed just now'); return { entries: [], next: null }; });
    await wait(2 * ASK_MS);
    expect(host.open().name).toBe('Typed just now');
    expect(host.queue.getStates().wf).toMatchObject({ conflict: true });
  });
});

describe('what is the tab\'s own', () => {
  it('waits for the answer of a save on its way, and then has nothing to read', async () => {
    const host = editor();
    host.follow();
    await wait(1_000);
    let answer!: (row: { updatedAt: string }) => void;
    website.saveCloudWorkflow.mockReturnValueOnce(new Promise(resolve => { answer = resolve; }));
    host.edit('Mine');
    const saving = host.queue.saveNow(host.open());
    const revision = host.saveElsewhere('Mine');
    await wait(2 * ASK_MS);
    expect(host.rowsRead()).toBe(0);
    answer({ updatedAt: revision });
    await saving;
    await wait(2 * ASK_MS);
    expect(host.rowsRead()).toBe(0);
    expect(host.queue.getStates()).toEqual({});
  });

  it('takes a state that holds what the tab holds without a word and without a step', async () => {
    const host = editor();
    host.follow();
    await wait(1_000);
    const revision = host.saveElsewhere('Loaded', {});
    await wait(ASK_MS);
    expect(host.queue.revision('wf')).toBe(revision);
    expect(host.adopt).not.toHaveBeenCalled();
    expect(audit.read).not.toHaveBeenCalled();
    expect(notices()).toEqual([]);
  });

  it('does not show the rows of a sample sheet that another window runs, nor the way back', async () => {
    const host = editor();
    host.follow();
    for (const row of ['Row 1', 'Row 2', 'Row 3']) {
      await wait(ASK_MS);
      host.saveElsewhere(row, { mine: true, notes: ['sheet'] });
    }
    await wait(ASK_MS);
    host.saveElsewhere('Loaded', { mine: true, notes: ['sheet'] });
    await wait(ASK_MS);
    expect(host.adopt).not.toHaveBeenCalled();
    expect(notices()).toEqual([]);
    expect(host.queue.isDirty(host.open())).toBe(false);
    // What stays there is what the workflow holds: the window that ran the sheet was closed before it put it back.
    host.saveElsewhere('Row that stayed', { mine: true, notes: ['sheet'] });
    await wait(MINUTE);
    expect(host.open().name).toBe('Row that stayed');
  });
});

describe('the runs of the team', () => {
  it('are read only when a newer one was created, and again when they could not be told', async () => {
    const host = editor();
    host.follow();
    await wait(4 * ASK_MS);
    expect(host.readRuns).toHaveBeenCalledTimes(1);
    host.startRunElsewhere();
    host.readRuns.mockResolvedValueOnce(false);
    await wait(ASK_MS);
    expect(host.readRuns).toHaveBeenCalledTimes(2);
    await wait(4 * ASK_MS);
    expect(host.readRuns).toHaveBeenCalledTimes(3);
  });

  it('are not read again for each tab that is opened', async () => {
    const host = editor();
    host.follow()();
    for (let tab = 0; tab < 3; tab += 1) {
      const stop = host.follow();
      await wait(ASK_MS);
      stop();
    }
    expect(host.readRuns).toHaveBeenCalledOnce();
  });

  it('are looked for in a chat without a saved workflow as well, and in a browser when the person comes back', async () => {
    const host = editor({ chat: true, serverBacked: false });
    host.follow();
    await wait(2 * ASK_MS);
    expect(host.readRuns).toHaveBeenCalledTimes(3);
    stops.splice(0).forEach(stop => stop());
    installMcpRuntime(undefined);

    const tab = editor({ serverBacked: false });
    tab.follow();
    await wait(2 * ASK_MS);
    expect(tab.readRuns).not.toHaveBeenCalled();
    await tab.back();
    expect(tab.readRuns).toHaveBeenCalledOnce();
  });
});

describe('the requests of one hour', () => {
  /** The pulses, rows, logs and run lists of an hour with one change and one run from elsewhere. */
  async function anHour(chat: boolean, each: (minute: number) => void): Promise<number> {
    const host = editor({ chat });
    host.follow();
    for (let minute = 0; minute < 60; minute += 1) {
      each(minute);
      await wait(MINUTE);
    }
    return host.asked() + host.rowsRead() + audit.read.mock.calls.length + host.readRuns.mock.calls.length;
  }
  it.each([false, true])('are 452 at work, 177 when nobody is there, and 2 when hidden (in a chat: %s)', async chat => {
    expect(await anHour(chat, () => { window.dispatchEvent(new Event('pointerdown')); })).toBe(452);
    stops.splice(0).forEach(stop => stop());
    vi.clearAllMocks();
    expect(await anHour(chat, () => undefined)).toBe(177);
    stops.splice(0).forEach(stop => stop());
    vi.clearAllMocks();
    expect(await anHour(chat, minute => { if (minute === 0) setTimeout(() => { hidden = true; document.dispatchEvent(new Event('visibilitychange')); }, 1); })).toBe(2);
  });
});
