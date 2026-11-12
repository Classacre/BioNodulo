import { act } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { executeCommand } from '../commands/registry';
import { oneSubmissionAtATime } from '../features/runs/oneSubmissionAtATime';
import { installTestCommands, type TestCommands, type TestContext } from './helpers/commands';

const RUN_KEY = { key: 'r', code: 'KeyR', ctrlKey: true } satisfies KeyboardEventInit;

function press(init: KeyboardEventInit): KeyboardEvent {
  const event = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init });
  act(() => { document.body.dispatchEvent(event); });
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
      // The key stays claimed, so the browser does not reload the page instead.
      expect(press({ ...RUN_KEY, repeat: true }).defaultPrevented).toBe(true);
    }

    expect(services.runWorkflow).toHaveBeenCalledOnce();
  });

  it('does not submit while a submission is in flight, from the key or the palette', async () => {
    const { services } = install({ isRunning: true });

    expect(press(RUN_KEY).defaultPrevented).toBe(true);
    await expect(executeCommand('workflow.run')).resolves.toBe(false);
    expect(services.runWorkflow).not.toHaveBeenCalled();

    act(() => commands!.setContext({ isRunning: false }));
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

  it('gives Run selected and the batch sheet the same guards as Run', async () => {
    const executeSelected = vi.fn();
    const { services } = install({ isRunning: true, canvas: { executeSelected } as never });

    await expect(executeCommand('workflow.runSelected')).resolves.toBe(false);
    await expect(executeCommand('workflow.batchSheet')).resolves.toBe(false);
    expect(executeSelected).not.toHaveBeenCalled();
    expect(services.openDialog).not.toHaveBeenCalled();

    act(() => commands!.setContext({ isRunning: false }));
    await expect(executeCommand('workflow.runSelected')).resolves.toBe(true);
    await expect(executeCommand('workflow.batchSheet')).resolves.toBe(true);
    expect(executeSelected).toHaveBeenCalledOnce();
    expect(services.openDialog).toHaveBeenCalledExactlyOnceWith('batchSheet');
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
