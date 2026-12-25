// An edit of the open workflow draws the canvas and what shows the workflow,
// not the chrome around it: the top bar and the rail take nothing that changes
// with an edit, and the tab strip is drawn again only when a tab's save state
// changes. This renders the whole editor and counts the renders of each of the
// three through a child that only it draws.
import { createElement } from 'react';
import { act, render, waitFor } from '@testing-library/react';
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import { getCommandContext } from '../commands/context';
import { LOCAL_WORKFLOWS_KEY } from '../features/workflow/localWorkflowStore';
import type { Workflow, WorkflowNode } from '../types';

const drawn = vi.hoisted(() => ({ topBar: 0, rail: 0, tabs: 0 }));

vi.mock('../api/events', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/events')>()),
  connectEvents: vi.fn(),
  closeEvents: vi.fn(),
}));
// The application menu is drawn by the top bar alone, Help by the rail alone.
vi.mock('../components/layout/AppMenu', () => ({ default: () => { drawn.topBar += 1; return null; } }));
vi.mock('../components/layout/HelpMenu', () => ({ default: () => { drawn.rail += 1; return null; } }));
// Each tab of the strip asks for its saving mark once per render of the strip.
vi.mock('../features/workflow/saveState', async importOriginal => {
  const original = await importOriginal<typeof import('../features/workflow/saveState')>();
  return { ...original, useSavingMark: (state: Parameters<typeof original.useSavingMark>[0]) => { drawn.tabs += 1; return original.useSavingMark(state); } };
});

const step = (id: string, threads: number): WorkflowNode => ({ id, type: 'string_primitive', position: [0, 0], params: { value: String(threads) } });
const open: Workflow = {
  id: 'wf-renders', version: '2.0', app: 'bionodulo', name: 'Renders', description: '',
  nodes: [step('first', 1), step('second', 2)], edges: [], outputs: {}, parameters: [],
};

const replies: Record<string, unknown> = {
  '/api/config': { editorMode: false },
  '/api/settings': {},
  '/api/host_status': { ready: true, checks: {}, missing_required: [], missing_optional: [], message: 'ready' },
  '/api/object_info': {},
  '/api/workflow/validate': { valid: true, errors: [], warnings: [] },
  '/api/queue': { pending: [], running: null },
  '/api/history': { history: [] },
};

let App: typeof import('../App').default;

beforeAll(async () => {
  Element.prototype.scrollIntoView = vi.fn();
  localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ version: 1, activeIndex: 0, workflows: [open] }));
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const path = new URL(String(input instanceof Request ? input.url : input), 'http://localhost').pathname;
    return new Response(JSON.stringify(replies[path] ?? {}), { status: 200, headers: { 'Content-Type': 'application/json' } });
  }));
  // The editor is imported once the stored tab and the replies are in place.
  // Its first transform takes seconds, which belong to no assertion of the test.
  App = (await import('../App')).default;
}, 60_000);

afterAll(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

const settle = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 30)); });

/** An edit of one node's value, as the canvas and the dialogs hand one over. */
function editValue(nodeId: string, value: string) {
  act(() => {
    const services = getCommandContext()!.services;
    const nodes = services.getActiveWorkflow().nodes.map(node => (node.id === nodeId ? { ...node, params: { value } } : node));
    services.editNodes(nodes);
  });
}

describe('an edit of the open workflow', () => {
  it('draws neither the top bar nor the rail, and the tab strip only for the tab\'s save state, and each edit can be undone', async () => {
    render(createElement(App));
    await waitFor(() => expect(document.querySelector('.react-flow__pane')).not.toBeNull(), { timeout: 10_000 });
    await waitFor(() => expect(getCommandContext()?.services.getActiveWorkflow().id).toBe('wf-renders'));
    // Let the start settle: the configuration, the settings, the catalogue and the local write of the tabs.
    await settle();
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 700)); });
    expect(drawn.topBar).toBeGreaterThan(0);
    expect(drawn.rail).toBeGreaterThan(0);
    expect(drawn.tabs).toBeGreaterThan(0);
    const before = { ...drawn };

    // The first edit makes the tab's work wait for its write: the strip says so once.
    editValue('first', 'edited');
    await settle();
    expect(getCommandContext()!.services.getActiveWorkflow().nodes[0].params.value).toBe('edited');
    const afterFirst = { ...drawn };
    expect(afterFirst.topBar).toBe(before.topBar);
    expect(afterFirst.rail).toBe(before.rail);

    // More edits while that write waits draw none of the three.
    editValue('first', 'edited again');
    editValue('second', 'also edited');
    await settle();
    expect(getCommandContext()!.services.getActiveWorkflow().nodes[1].params.value).toBe('also edited');
    expect(drawn).toEqual(afterFirst);

    // Each edit a dialog hands over is one undo step.
    const values = () => getCommandContext()!.services.getActiveWorkflow().nodes.map(node => node.params.value);
    act(() => getCommandContext()!.services.undo());
    await settle();
    expect(values()).toEqual(['edited again', '2']);
    act(() => getCommandContext()!.services.undo());
    await settle();
    expect(values()).toEqual(['edited', '2']);
    act(() => getCommandContext()!.services.redo());
    await settle();
    expect(values()).toEqual(['edited again', '2']);

    // So is one inside a group, which hands over the links as well.
    act(() => {
      const services = getCommandContext()!.services;
      const { nodes } = services.getActiveWorkflow();
      services.editNodes(nodes.map(node => ({ ...node, params: { value: 'both' } })), [
        { id: 'link', from: { node: 'first', output: 'value' }, to: { node: 'second', input: 'value' } },
      ]);
    });
    await settle();
    expect(values()).toEqual(['both', 'both']);
    expect(getCommandContext()!.services.getActiveWorkflow().edges).toHaveLength(1);
    act(() => getCommandContext()!.services.undo());
    await settle();
    expect(values()).toEqual(['edited again', '2']);
    expect(getCommandContext()!.services.getActiveWorkflow().edges).toHaveLength(0);
  });
});
