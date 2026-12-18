import { act, render, renderHook } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, describe, expect, it } from 'vitest';
import { executeCommand } from '../commands/registry';
import { getCommandContext } from '../commands/context';
import { useCommand } from '../commands/useCommand';
import { runSubmittingAtom } from '../state/runAtoms';
import { LOCAL_BROWSER_STORAGE_SCOPE } from '../utils/browserStorageScope';
import type { Workflow, WorkflowNode } from '../types';
import { stubCommandServices } from '../test/helpers/commands';
import { useCommandHost, type CommandHost } from './useCommandHost';

const store = getDefaultStore();
const node = (id: string, type = 'fastqc'): WorkflowNode => ({ id, type, position: [0, 0], params: {} });
const flow = (nodes: WorkflowNode[]): Workflow => ({ id: 'wf', version: '1', app: 'bionodulo', name: 'Flow', description: '', nodes, edges: [], groups: [] });

function host(workflow: Workflow, services = stubCommandServices()): CommandHost {
  return {
    editorMode: false, signedIn: false, readOnlyViewer: false, hostGuest: false, workflow,
    canvasRef: { current: null }, storageScope: LOCAL_BROWSER_STORAGE_SCOPE, services,
  };
}

/** A control that shows whether Run may run, and counts its renders. */
function RunState({ renders }: { renders: { count: number } }) {
  renders.count += 1;
  return <span data-testid="run">{String(useCommand('workflow.run').enabled)}</span>;
}

afterEach(() => {
  store.set(runSubmittingAtom, false);
});

describe('the command host', () => {
  it('publishes this render\'s services, and draws Run again only when what the workflow holds changes', async () => {
    const renders = { count: 0 };
    const view = render(<RunState renders={renders} />);
    const empty = flow([]);
    const { rerender, unmount } = renderHook((props: CommandHost) => useCommandHost(props), { initialProps: host(empty) });
    expect(view.getByTestId('run')).toHaveTextContent('false');
    expect(getCommandContext()?.openWorkflowHolds).toBe('nothing');

    const firstStep = flow([node('a')]);
    const services = stubCommandServices();
    rerender(host(firstStep, services));
    expect(view.getByTestId('run')).toHaveTextContent('true');
    const drawn = renders.count;

    // Another edit that leaves a step there draws nothing that shows the rule.
    rerender(host(flow([node('a'), node('b')]), stubCommandServices()));
    rerender(host(flow([node('a'), node('b', 'note')]), services));
    expect(renders.count).toBe(drawn);
    expect(getCommandContext()?.services.getActiveWorkflow().nodes.map(item => item.id)).toEqual(['a', 'b']);
    // A command runs with the services of the last render.
    await act(async () => { await executeCommand('workflow.run'); });
    expect(services.runWorkflow).toHaveBeenCalledOnce();

    rerender(host(flow([node('n', 'note')]), services));
    expect(getCommandContext()?.openWorkflowHolds).toBe('nodes');
    expect(view.getByTestId('run')).toHaveTextContent('false');

    unmount();
    expect(getCommandContext()).toBeNull();
    view.unmount();
  });

  it('says a submission is under way without being drawn again for it', () => {
    let hostRenders = 0;
    const { unmount } = renderHook(() => {
      hostRenders += 1;
      useCommandHost(host(flow([node('a')])));
    });
    const before = hostRenders;
    expect(getCommandContext()?.submittingRun).toBe(false);

    act(() => store.set(runSubmittingAtom, true));
    expect(getCommandContext()?.submittingRun).toBe(true);
    act(() => store.set(runSubmittingAtom, false));
    expect(getCommandContext()?.submittingRun).toBe(false);
    expect(hostRenders).toBe(before);
    unmount();
  });
});
