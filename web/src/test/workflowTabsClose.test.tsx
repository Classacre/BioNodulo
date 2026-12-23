import { act, fireEvent, render, renderHook, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import WorkflowTabs, { type WorkflowTab } from '../components/layout/WorkflowTabs';
import { SAVED } from '../features/workflow/saveState';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import type { Workflow } from '../types';

function workflow(id: string): Workflow {
  return { id, version: '2.0', app: 'bionodulo', name: id, description: '', nodes: [], edges: [], outputs: {}, parameters: [] };
}

function seedLocalTabs(ids: string[], activeIndex: number) {
  localStorage.setItem('bionodulo.local.workflows', JSON.stringify({ version: 1, activeIndex, workflows: ids.map(workflow) }));
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class ResizeObserver {
    observe() {}
    unobserve() {}
    disconnect() {}
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe('WorkflowTabs bulk close menu', () => {
  const tabs: WorkflowTab[] = ['A', 'B', 'C', 'D'].map(id => ({ id, name: id, save: SAVED }));

  async function openMenuOn(name: string) {
    const onClose = vi.fn();
    const onCloseMany = vi.fn();
    render(
      <WorkflowTabs tabs={tabs} active={0} onChange={() => undefined} onClose={onClose} onCloseMany={onCloseMany} onAdd={() => undefined} />,
    );
    fireEvent.contextMenu(screen.getByText(name));
    // The menu loads on first use.
    await screen.findByRole('menu');
    return { onClose, onCloseMany };
  }

  it('closes exactly the tabs to the left of the clicked tab in one batch', async () => {
    const { onClose, onCloseMany } = await openMenuOn('C');
    fireEvent.click(screen.getByText('Close tabs to left'));
    expect(onCloseMany).toHaveBeenCalledExactlyOnceWith(['A', 'B']);
    expect(onClose).not.toHaveBeenCalled();
  });

  it('closes exactly the tabs to the right of the clicked tab in one batch', async () => {
    const { onCloseMany } = await openMenuOn('B');
    fireEvent.click(screen.getByText('Close tabs to right'));
    expect(onCloseMany).toHaveBeenCalledExactlyOnceWith(['C', 'D']);
  });

  it('closes every other tab in one batch', async () => {
    const { onCloseMany } = await openMenuOn('C');
    fireEvent.click(screen.getByText('Close other tabs'));
    expect(onCloseMany).toHaveBeenCalledExactlyOnceWith(['A', 'B', 'D']);
  });

  it('closes nothing when there is nothing to the left', async () => {
    const { onCloseMany } = await openMenuOn('A');
    fireEvent.click(screen.getByText('Close tabs to left'));
    expect(onCloseMany).not.toHaveBeenCalled();
  });
});

describe('useWorkflow closeTabs', () => {
  const openIds = (result: { current: ReturnType<typeof useWorkflow> }) => result.current.workflows.map(wf => wf.id);

  it.each([
    { label: 'left of C', closing: ['A', 'B'], remaining: ['C', 'D'] },
    { label: 'right of B', closing: ['C', 'D'], remaining: ['A', 'B'] },
    { label: 'others of B', closing: ['A', 'C', 'D'], remaining: ['B'] },
    { label: 'others of C', closing: ['A', 'B', 'D'], remaining: ['C'] },
  ])('closes $label and keeps the rest in order', ({ closing, remaining }) => {
    seedLocalTabs(['A', 'B', 'C', 'D'], remaining.includes('B') ? 1 : 2);
    const { result } = renderHook(() => useWorkflow());
    const activeBefore = result.current.activeWorkflow.id;
    act(() => result.current.closeTabs(closing));
    expect(openIds(result)).toEqual(remaining);
    expect(result.current.activeWorkflow.id).toBe(activeBefore);
  });

  it('keeps the active workflow when a tab before it closes', () => {
    seedLocalTabs(['A', 'B', 'C'], 1);
    const { result } = renderHook(() => useWorkflow());
    act(() => result.current.closeTab(0));
    expect(openIds(result)).toEqual(['B', 'C']);
    expect(result.current.activeWorkflow.id).toBe('B');
    expect(result.current.activeIndex).toBe(0);
  });

  it('moves to the nearest surviving neighbour when the active tab closes', () => {
    seedLocalTabs(['A', 'B', 'C', 'D'], 1);
    const { result } = renderHook(() => useWorkflow());
    act(() => result.current.closeTabs(['B', 'C']));
    expect(result.current.activeWorkflow.id).toBe('D');

    act(() => result.current.closeTabs(['D']));
    expect(result.current.activeWorkflow.id).toBe('A');
  });

  it('leaves one blank draft when every tab closes', () => {
    seedLocalTabs(['A', 'B'], 0);
    const { result } = renderHook(() => useWorkflow());
    act(() => result.current.closeTabs(['A', 'B']));
    expect(result.current.workflows).toHaveLength(1);
    expect(result.current.activeIndex).toBe(0);
    expect(['A', 'B']).not.toContain(result.current.activeWorkflow.id);
  });

  it('composes two closes issued in the same event', () => {
    seedLocalTabs(['A', 'B', 'C', 'D'], 3);
    const { result } = renderHook(() => useWorkflow());
    act(() => {
      result.current.closeTabs(['A']);
      result.current.closeTabs(['B']);
    });
    expect(openIds(result)).toEqual(['C', 'D']);
    expect(result.current.activeWorkflow.id).toBe('D');
  });
});
