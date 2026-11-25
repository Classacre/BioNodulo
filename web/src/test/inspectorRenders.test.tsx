import { act, cleanup, render } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { memo } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import InspectorPanel, { type InspectorHost } from '../features/inspector/InspectorPanel';
import { canvasLevelAtom, selectedNodeIdsAtom } from '../features/inspector/inspectorState';
import { setLanguage } from '../i18n';
import type { ObjectInfo, WorkflowEdge, WorkflowNode } from '../types';

// The parameter list and the outline are memoised: the panel hands them the
// same callbacks on every render, so a render of the panel that changes
// nothing they show (a resize drag, a move of another node, the shell's own
// render) does not draw their rows again.

const renders = vi.hoisted(() => ({ params: 0, outline: 0 }));
vi.mock('../features/inspector/InspectorParams', async importOriginal => {
  const real = await importOriginal<typeof import('../features/inspector/InspectorParams')>();
  const Counted = (props: Parameters<typeof real.default>[0]) => {
    renders.params += 1;
    return <real.default {...props} />;
  };
  return { ...real, default: memo(Counted) };
});
vi.mock('../features/inspector/WorkflowOutline', async importOriginal => {
  const real = await importOriginal<typeof import('../features/inspector/WorkflowOutline')>();
  const Counted = (props: Parameters<typeof real.default>[0]) => {
    renders.outline += 1;
    return <real.default {...props} />;
  };
  return { ...real, default: memo(Counted) };
});

const store = getDefaultStore();
const objectInfo: ObjectInfo = {
  trim: {
    id: 'trim', display_name: 'Trim reads', category: 'trimming',
    input_types: { required: { reads: { type: 'FASTQ' } }, optional: { quality: { type: 'INT', default: 20 } } },
    return_types: ['FASTQ'], return_names: ['trimmed'],
  },
};
const nodes: WorkflowNode[] = [
  { id: 'a', type: 'trim', position: [0, 0], params: {} },
  { id: 'b', type: 'trim', position: [300, 0], params: { quality: 30 } },
];
const edges: WorkflowEdge[] = [];

function level(next: WorkflowNode[], selected: string[]) {
  act(() => {
    store.set(canvasLevelAtom, { nodes: next, edges });
    store.set(selectedNodeIdsAtom, selected);
  });
}

beforeEach(async () => {
  await setLanguage('en');
  renders.params = 0;
  renders.outline = 0;
});

afterEach(() => {
  cleanup();
  act(() => {
    store.set(canvasLevelAtom, null);
    store.set(selectedNodeIdsAtom, []);
  });
});

describe('what the inspector draws again', () => {
  it('leaves the parameter list of a node alone when another node moves or the shell renders', () => {
    const host: InspectorHost = { objectInfo, focusNode: vi.fn() };
    level(nodes, ['b']);
    const view = render(<InspectorPanel host={host} onClose={vi.fn()} />);
    expect(renders.params).toBe(1);

    // Another node moves: a new level whose shown node is the same object.
    level([{ ...nodes[0], position: [40, 40] }, nodes[1]], ['b']);
    // The shell renders and hands a new host and a new close handler.
    view.rerender(<InspectorPanel host={{ ...host }} onClose={vi.fn()} />);
    expect(renders.params).toBe(1);

    // An edit of the node itself draws it again.
    level([nodes[0], { ...nodes[1], params: { quality: 31 } }], ['b']);
    expect(renders.params).toBe(2);
  });

  it('leaves the outline alone when the shell renders, and calls the newest host', () => {
    const first: InspectorHost = { objectInfo, focusNode: vi.fn() };
    level(nodes, []);
    const view = render(<InspectorPanel host={first} onClose={vi.fn()} />);
    expect(renders.outline).toBe(1);

    const second: InspectorHost = { objectInfo, focusNode: vi.fn() };
    view.rerender(<InspectorPanel host={second} onClose={vi.fn()} />);
    expect(renders.outline).toBe(1);
    act(() => { view.getAllByRole('button', { name: /Trim reads/ })[0].click(); });
    expect(second.focusNode).toHaveBeenCalledWith('a');
    expect(first.focusNode).not.toHaveBeenCalled();
  });
});
