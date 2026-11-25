import { act, render, screen } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { executeCommand } from '../commands/registry';
import { canvasRunScopeAtom, setRuns } from '../state/runs';
import { oneSubmissionAtATime } from '../features/runs/oneSubmissionAtATime';
import { ownRunIdsAtom, rememberOwnRun } from '../features/runs/runOwnership';
import { installTestCommands, type TestCommands, type TestContext } from './helpers/commands';

const apiMocks = vi.hoisted(() => ({ apiPost: vi.fn() }));
vi.mock('../api/client', async importOriginal => ({
  ...await importOriginal<typeof import('../api/client')>(),
  apiPost: apiMocks.apiPost,
}));

const RUN_KEY = { key: 'Enter', code: 'Enter', ctrlKey: true } satisfies KeyboardEventInit;

function press(init: KeyboardEventInit, target: EventTarget = document.body): KeyboardEvent {
  const event = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init });
  act(() => { target.dispatchEvent(event); });
  return event;
}

describe('commands that submit a run', () => {
  let commands: TestCommands | undefined;
  const install = (context: TestContext = {}) => {
    commands = installTestCommands(context);
    return commands;
  };

  afterEach(() => {
    commands?.dispose();
    commands = undefined;
  });

  it('submits one run while the Run key is held', () => {
    const { services } = install();

    press(RUN_KEY);
    for (let i = 0; i < 5; i += 1) {
      // The key stays claimed by Run, so nothing else acts on it meanwhile.
      expect(press({ ...RUN_KEY, repeat: true }).defaultPrevented).toBe(true);
    }

    expect(services.runWorkflow).toHaveBeenCalledOnce();
  });

  it('does not submit while a submission is in flight, from the key or the palette', async () => {
    const { services } = install({ submittingRun: true });

    expect(press(RUN_KEY).defaultPrevented).toBe(true);
    await expect(executeCommand('workflow.run')).resolves.toBe(false);
    expect(services.runWorkflow).not.toHaveBeenCalled();

    act(() => commands!.setContext({ submittingRun: false }));
    await expect(executeCommand('workflow.run')).resolves.toBe(true);
    expect(services.runWorkflow).toHaveBeenCalledOnce();
  });

  it('never submits for a view-only collaboration guest', async () => {
    const { services } = install({ readOnlyViewer: true });

    press(RUN_KEY);
    await expect(executeCommand('workflow.run')).resolves.toBe(false);
    await expect(executeCommand('workflow.batchSheet')).resolves.toBe(false);
    await expect(executeCommand('workflow.runSelected')).resolves.toBe(false);

    expect(services.runWorkflow).not.toHaveBeenCalled();
    expect(services.openDialog).not.toHaveBeenCalled();
  });

  it("never submits for a guest of someone else's host, and keeps that host's files and assistant from them", async () => {
    const { services } = install({ hostGuest: true });

    press(RUN_KEY);
    await expect(executeCommand('workflow.run')).resolves.toBe(false);
    await expect(executeCommand('workflow.runSelected')).resolves.toBe(false);
    await expect(executeCommand('queue.clear')).resolves.toBe(false);
    await expect(executeCommand('rail.workspace')).resolves.toBe(false);
    await expect(executeCommand('ai.open')).resolves.toBe(false);
    expect(services.runWorkflow).not.toHaveBeenCalled();
    expect(services.toggleAI).not.toHaveBeenCalled();

    // The same person on their own machine has all of it.
    act(() => commands!.setContext({ hostGuest: false }));
    await expect(executeCommand('ai.open')).resolves.toBe(true);
    await expect(executeCommand('workflow.run')).resolves.toBe(true);
  });

  it('gives Run selected and the batch sheet the same guards as Run', async () => {
    const executeSelected = vi.fn();
    const { services } = install({ submittingRun: true, hasSelection: true, canvas: { executeSelected } as never });

    await expect(executeCommand('workflow.runSelected')).resolves.toBe(false);
    await expect(executeCommand('workflow.batchSheet')).resolves.toBe(false);
    expect(executeSelected).not.toHaveBeenCalled();
    expect(services.openDialog).not.toHaveBeenCalled();

    act(() => commands!.setContext({ submittingRun: false }));
    await expect(executeCommand('workflow.runSelected')).resolves.toBe(true);
    await expect(executeCommand('workflow.batchSheet')).resolves.toBe(true);
    expect(executeSelected).toHaveBeenCalledOnce();
    expect(services.openDialog).toHaveBeenCalledExactlyOnceWith('batchSheet');
  });
});

describe('Run selected', () => {
  it('has nothing to run on an empty selection, from the menu, the palette or a key', async () => {
    const executeSelected = vi.fn();
    const commands = installTestCommands({ hasSelection: false, canvas: { executeSelected } as never });
    try {
      await expect(executeCommand('workflow.runSelected')).resolves.toBe(false);
      expect(executeSelected).not.toHaveBeenCalled();
      act(() => commands.setContext({ hasSelection: true }));
      await expect(executeCommand('workflow.runSelected')).resolves.toBe(true);
      expect(executeSelected).toHaveBeenCalledOnce();
    } finally {
      commands.dispose();
    }
  });
});

describe('a workflow with nothing in it', () => {
  const workflowOf = (types: string[]) => ({
    id: 'wf', version: '1', app: 'bionodulo', name: 'Empty', description: '', edges: [], groups: [], outputs: [],
    nodes: types.map((type, index) => ({ id: `n${index}`, type, position: [0, 0] as [number, number], params: {} })),
  });

  it('cannot be run, run on the cloud or batched, and a canvas of notes and frames alone cannot either', async () => {
    let workflow = workflowOf([]);
    const commands = installTestCommands({ services: { getActiveWorkflow: () => workflow } });
    try {
      for (const id of ['workflow.run', 'workflow.runOnCloud', 'workflow.batchSheet']) {
        await expect(executeCommand(id)).resolves.toBe(false);
      }
      press(RUN_KEY);
      expect(commands.services.runWorkflow).not.toHaveBeenCalled();
      workflow = workflowOf(['note', 'group', 'reroute']);
      await expect(executeCommand('workflow.run')).resolves.toBe(false);
      workflow = workflowOf(['note', 'string_primitive']);
      await expect(executeCommand('workflow.run')).resolves.toBe(true);
      expect(commands.services.runWorkflow).toHaveBeenCalledOnce();
    } finally {
      commands.dispose();
    }
  });

  it('has nothing to arrange, and a snippet needs a selection', async () => {
    let workflow = workflowOf([]);
    const autoLayout = vi.fn();
    const commands = installTestCommands({ services: { getActiveWorkflow: () => workflow }, canvas: { autoLayout } as never });
    try {
      await expect(executeCommand('edit.autoLayout')).resolves.toBe(false);
      workflow = workflowOf(['note']);
      await expect(executeCommand('edit.autoLayout')).resolves.toBe(true);
      expect(autoLayout).toHaveBeenCalledOnce();

      await expect(executeCommand('workflow.saveSnippet')).resolves.toBe(false);
      act(() => commands.setContext({ hasSelection: true }));
      await expect(executeCommand('workflow.saveSnippet')).resolves.toBe(true);
      expect(commands.services.saveSnippet).toHaveBeenCalledOnce();
    } finally {
      commands.dispose();
    }
  });
});

describe('oneSubmissionAtATime', () => {
  it('submits once for two calls made before the first finishes', async () => {
    let finish!: () => void;
    const submit = vi.fn(async () => undefined)
      .mockImplementationOnce(() => new Promise<void>(resolve => { finish = resolve; }));
    const run = oneSubmissionAtATime({ current: false }, submit);

    const first = run();
    const second = run();
    finish();
    await Promise.all([first, second]);

    expect(submit).toHaveBeenCalledOnce();
    await run();
    expect(submit).toHaveBeenCalledTimes(2);
  });

  it('shares one in-flight flag between the submissions that use it', async () => {
    const inFlight = { current: false };
    let finish!: () => void;
    const runAll = oneSubmissionAtATime(inFlight, () => new Promise<void>(resolve => { finish = resolve; }));
    const runSelected = vi.fn(async (_ids: string[]) => undefined);
    const guardedSelected = oneSubmissionAtATime(inFlight, runSelected);

    const pending = runAll();
    await guardedSelected(['node-1']);
    expect(runSelected).not.toHaveBeenCalled();

    finish();
    await pending;
    await guardedSelected(['node-1']);
    expect(runSelected).toHaveBeenCalledExactlyOnceWith(['node-1']);
  });

  it('accepts the next submission after one fails', async () => {
    const submit = vi.fn().mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce(undefined);
    const run = oneSubmissionAtATime({ current: false }, submit);

    await expect(run()).rejects.toThrow('offline');
    await run();

    expect(submit).toHaveBeenCalledTimes(2);
  });
});

describe('the Run and Stop keys inside a field', () => {
  let commands: TestCommands | undefined;
  const store = getDefaultStore();
  afterEach(() => {
    commands?.dispose();
    commands = undefined;
    setRuns([]);
    store.set(canvasRunScopeAtom, { workflow: null, editorMode: false, cloudSources: new Map() });
    store.set(ownRunIdsAtom, new Set<string>());
  });

  it('runs from a node field once the field has handed over its value', async () => {
    commands = installTestCommands();
    const first = commands.services.runWorkflow;
    const next = vi.fn();
    // A field of a node commits on blur, and the editor publishes the run
    // handler of the workflow with the new value.
    render(
      <div className="react-flow__node">
        <input aria-label="threads" onBlur={() => commands!.setContext({ services: { ...commands!.services, runWorkflow: next } } as never)} />
      </div>,
    );
    const field = screen.getByLabelText('threads');
    field.focus();

    expect(press({ ...RUN_KEY }, field).defaultPrevented).toBe(true);
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 10)); });

    expect(field).not.toHaveFocus();
    expect(first).not.toHaveBeenCalled();
    expect(next).toHaveBeenCalledOnce();
  });

  it('leaves Ctrl+Enter to fields outside the canvas, such as the assistant chat', () => {
    commands = installTestCommands();
    render(<input aria-label="chat" />);
    const chat = screen.getByLabelText('chat');
    chat.focus();

    expect(press({ ...RUN_KEY }, chat).defaultPrevented).toBe(false);
    expect(commands.services.runWorkflow).not.toHaveBeenCalled();
  });

  it('stops the open workflow\'s run on Ctrl+Alt+Enter, also from a node field', async () => {
    commands = installTestCommands();
    apiMocks.apiPost.mockReset().mockResolvedValue({});
    // Nothing to stop: the command is disabled.
    await expect(executeCommand('run.stop')).resolves.toBe(false);

    store.set(canvasRunScopeAtom, { workflow: { id: 'wf-test', nodes: [] } as never, editorMode: false, cloudSources: new Map() });
    rememberOwnRun('r1');
    setRuns([{ run_id: 'r1', workflow_id: 'wf-test', status: 'running', workflow_name: 'Flow', node_statuses: [],
      node_outputs: {}, execution_plan: [], previews: {}, artifacts: {}, start_time: new Date().toISOString() }]);
    render(<div className="react-flow__node"><input aria-label="threads" /></div>);
    const field = screen.getByLabelText('threads');
    field.focus();

    expect(press({ key: 'Enter', code: 'Enter', ctrlKey: true, altKey: true }, field).defaultPrevented).toBe(true);
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });
    expect(apiMocks.apiPost).toHaveBeenCalledExactlyOnceWith('/api/queue/r1/cancel');
    expect(commands.services.runWorkflow).not.toHaveBeenCalled();
  });
});
