import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import type { Workflow } from '../types';

const STORAGE_KEY = 'bionodulo.local.workflows';

function workflow(id: string | undefined, name = id ?? 'unnamed'): Workflow {
  return { id, version: '2.0', app: 'bionodulo', name, description: '', nodes: [], edges: [], groups: [], outputs: {}, parameters: [] };
}

function seed(workflows: Workflow[], activeIndex = 0) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify({ version: 1, activeIndex, workflows }));
}

function stored(): Array<{ id: string; name: string }> {
  return (JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}').workflows ?? [])
    .map(({ id, name }: Workflow) => ({ id, name }));
}

const tabs = (result: { current: ReturnType<typeof useWorkflow> }) => result.current.workflows.map(({ id, name }) => ({ id, name }));

afterEach(() => { localStorage.clear(); });

describe('desktop tab identity', () => {
  it('opens a workflow whose id is already open under a fresh id, and closing it keeps the original', () => {
    seed([workflow('X', 'original')]);
    const { result } = renderHook(() => useWorkflow());

    let openedId = '';
    act(() => { openedId = result.current.addWorkflow(workflow('X', 'imported')); });

    expect(openedId).not.toBe('X');
    expect(tabs(result)).toEqual([{ id: 'X', name: 'original' }, { id: openedId, name: 'imported' }]);

    // The tabs are written once edits pause, and at once when the page goes away.
    act(() => { window.dispatchEvent(new Event('pagehide')); });
    expect(stored()).toEqual([{ id: 'X', name: 'original' }, { id: openedId, name: 'imported' }]);

    act(() => result.current.closeTab(1));

    expect(tabs(result)).toEqual([{ id: 'X', name: 'original' }]);
    act(() => { window.dispatchEvent(new Event('pagehide')); });
    expect(stored()).toEqual([{ id: 'X', name: 'original' }]);
  });

  it('gives an import without an id an id of its own, not the open tab\'s', () => {
    seed([workflow('X', 'original')]);
    const { result } = renderHook(() => useWorkflow());

    let openedId = '';
    act(() => { openedId = result.current.addWorkflow(workflow(undefined, 'pasted')); });

    expect(openedId).toBeTruthy();
    expect(openedId).not.toBe('X');
    expect(result.current.activeWorkflow).toMatchObject({ id: openedId, name: 'pasted' });
  });

  it('keeps distinct ids for two converter imports added in the same event', () => {
    const { result } = renderHook(() => useWorkflow());

    const opened: string[] = [];
    act(() => {
      opened.push(result.current.addWorkflow(workflow('imported_nextflow', 'Pipeline 1')));
      opened.push(result.current.addWorkflow(workflow('imported_nextflow', 'Pipeline 2')));
    });

    const ids = result.current.workflows.map(wf => wf.id);
    expect(new Set(ids).size).toBe(ids.length);
    expect(ids.slice(-2)).toEqual(opened);
    expect(opened[0]).toBe('imported_nextflow');
  });

  it('keeps an imported id that is not open, so the workflow keeps its runs', () => {
    seed([workflow('X', 'original'), workflow('Y', 'other')]);
    const { result } = renderHook(() => useWorkflow());
    act(() => result.current.closeTabs(['Y']));

    let openedId = '';
    act(() => { openedId = result.current.addWorkflow(workflow('Y', 'reopened')); });

    expect(openedId).toBe('Y');
  });

  it('repairs stored tabs that share an id, and closing one keeps the other after a reload', () => {
    seed([workflow('X', 'first'), workflow('X', 'second'), workflow('Z', 'third')], 1);
    const { result, unmount } = renderHook(() => useWorkflow());

    const ids = result.current.workflows.map(wf => wf.id);
    expect(ids[0]).toBe('X');
    expect(new Set(ids).size).toBe(3);
    expect(result.current.activeWorkflow.name).toBe('second');

    act(() => result.current.closeTabs([ids[1]]));
    expect(tabs(result).map(tab => tab.name)).toEqual(['first', 'third']);
    unmount();

    const { result: reloaded } = renderHook(() => useWorkflow());
    expect(tabs(reloaded)).toEqual([{ id: 'X', name: 'first' }, { id: 'Z', name: 'third' }]);
  });

  it('closes exactly the tab at the given position', () => {
    seed([workflow('A'), workflow('B'), workflow('C')], 2);
    const { result } = renderHook(() => useWorkflow());

    act(() => result.current.closeTab(1));

    expect(tabs(result).map(tab => tab.id)).toEqual(['A', 'C']);
    expect(result.current.activeWorkflow.id).toBe('C');
  });
});
