import { render, screen, waitFor, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import '../i18n';
import WorkflowCanvas from '../components/canvas/WorkflowCanvas';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import type { ObjectInfo, WorkflowEdge, WorkflowNode } from '../types';

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

const objectInfo: ObjectInfo = {
  text: {
    id: 'text', display_name: 'Text', category: 'primitive',
    input_types: { required: { value: { type: 'STRING', default: '' } } },
    return_names: ['value'], return_types: ['STRING'],
  },
  upper: {
    id: 'upper', display_name: 'Upper case', category: 'utils',
    input_types: {
      required: { string: { type: 'STRING', default: '', label: 'Text in' }, reads: { type: 'FASTQ' } },
      optional: { count: { type: 'INT', default: 2, min: 1, max: 9 }, mode: { type: 'STRING', default: 'a', options: ['a', 'b'] } },
    },
    return_names: ['result'], return_types: ['STRING'],
  },
  input_file: {
    id: 'input_file', display_name: 'Input File', category: 'Input',
    input_types: { required: { file: { type: 'FILE', brings_in: 'file' } }, optional: { source: { type: 'STRING', options: ['auto', 'local'], default: 'auto' } } },
    return_names: ['file'], return_types: ['FILE'],
  },
};

const source: WorkflowNode = { id: 'src', type: 'text', position: [0, 0], params: { value: 'hello' }, ui: { title: 'Greeting' } };
const upper: WorkflowNode = { id: 'up', type: 'upper', position: [300, 0], params: { string: 'kept value', count: 3 } };
const intoString: WorkflowEdge = { id: 'e1', from: { node: 'src', output: 'value' }, to: { node: 'up', input: 'string' } };

function canvas(nodes: WorkflowNode[], edges: WorkflowEdge[], onNodesChange = vi.fn(), onEdgesChange = vi.fn()) {
  return <WorkflowCanvas nodes={nodes} edges={edges} objectInfo={objectInfo} workflowId="linked" workflowName="Linked"
    onNodesChange={onNodesChange} onEdgesChange={onEdgesChange} onPushHistory={vi.fn()} snapToGrid={false} showMinimap={false} />;
}

const row = (container: HTMLElement, nodeId: string, key: string) =>
  container.querySelector<HTMLElement>(`.bio-node[data-node-id="${nodeId}"] [data-widget="${key}"]`)!;
// jsdom measures nothing, so React Flow keeps the nodes hidden: their fields are found by tag, not by role.
const fieldOf = (element: HTMLElement) => element.querySelector('input, textarea, select');
const handlesOf = (container: HTMLElement, nodeId: string) =>
  Array.from(container.querySelectorAll<HTMLElement>(`.bio-node[data-node-id="${nodeId}"] .react-flow__handle`));

beforeEach(() => { getDefaultStore().set(resetSubgraphNavAtom); });

describe('a parameter fed by a link', () => {
  it('shows its label and "linked" instead of a field; without the link the field comes back with its value', async () => {
    const view = render(canvas([source, upper], [intoString]));
    await screen.findByText('Upper case');

    const linked = row(view.container, 'up', 'string');
    expect(within(linked).getByText('Text in')).toBeInTheDocument();
    expect(within(linked).getByText('linked')).toBeInTheDocument();
    expect(fieldOf(linked)).toBeNull();
    expect(linked.querySelector('.react-flow__handle')).toHaveClass('connected');
    // The other parameters keep their fields.
    expect(fieldOf(row(view.container, 'up', 'count'))).toHaveValue('3');

    view.rerender(canvas([source, upper], []));
    await waitFor(() => expect(within(row(view.container, 'up', 'string')).queryByText('linked')).toBeNull());
    expect(fieldOf(row(view.container, 'up', 'string'))).toHaveValue('kept value');
    expect(row(view.container, 'up', 'string').querySelector('.react-flow__handle')).not.toHaveClass('connected');
  });

  it('gives every parameter drawn as a field a connection point, the choices too, and nothing else an extra one', async () => {
    const file: WorkflowNode = { id: 'in', type: 'input_file', position: [0, 300], params: {} };
    const view = render(canvas([source, upper, file], []));
    await screen.findByText('Upper case');

    expect(handlesOf(view.container, 'up').map(handle => handle.dataset.port)).toEqual([
      'in:reads', 'out:result', 'in:string', 'in:count', 'in:mode',
    ]);
    expect(handlesOf(view.container, 'up').map(handle => handle.dataset.type)).toEqual(['FASTQ', 'STRING', 'STRING', 'INT', 'STRING']);
    // Input File's path is a port row with a field: one handle, on the row.
    expect(handlesOf(view.container, 'in').map(handle => handle.dataset.port)).toEqual(['in:file', 'out:file', 'in:source']);
    for (const handle of handlesOf(view.container, 'up')) expect(handle.style.getPropertyValue('--port-color')).toMatch(/^#[0-9a-f]{6}$/);
  });

  it('opens a node saved with promoted inputs like any other, and writes nothing back', async () => {
    const onNodesChange = vi.fn();
    const saved: WorkflowNode = { ...upper, ui: { promotedInputs: ['string', 'count'] } };
    const view = render(canvas([source, saved], [intoString], onNodesChange));
    await screen.findByText('Upper case');

    expect(handlesOf(view.container, 'up').filter(handle => handle.dataset.handleid === 'string')).toHaveLength(1);
    expect(fieldOf(row(view.container, 'up', 'count'))).toHaveValue('3');
    expect(onNodesChange).not.toHaveBeenCalled();
  });

  it('keeps a header handle for a linked parameter of a collapsed node, and none for the others', async () => {
    const collapsed: WorkflowNode = { ...upper, ui: { collapsed: true } };
    const view = render(canvas([source, collapsed], [intoString]));
    await waitFor(() => expect(view.container.querySelector('.bio-node[data-node-id="up"].bio-node-collapsed')).not.toBeNull());

    const ids = handlesOf(view.container, 'up').map(handle => handle.dataset.handleid);
    expect(ids).toEqual(['reads', 'result', 'string']);
    expect(handlesOf(view.container, 'up').find(handle => handle.dataset.handleid === 'string')).toHaveStyle({ top: '16px' });
  });
});
