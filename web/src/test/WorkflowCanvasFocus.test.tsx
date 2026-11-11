import { act, render, screen, waitFor } from '@testing-library/react';
import { createRef } from 'react';
import { describe, expect, it, vi } from 'vitest';
import '../i18n';
import WorkflowCanvas from '../components/canvas/WorkflowCanvas';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import type { ObjectInfo, WorkflowNode } from '../types';

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

const objectInfo: ObjectInfo = {
  debug: { id: 'debug', display_name: 'Debug', category: 'Utility', input_types: { required: {} }, return_names: [], return_types: [] },
};
const nodes: WorkflowNode[] = [
  { id: 'first', type: 'debug', position: [0, 0], params: {}, ui: { title: 'First' } },
  { id: 'second', type: 'debug', position: [300, 0], params: {}, ui: { title: 'Second' } },
];

const selected = (container: HTMLElement) => Array.from(container.querySelectorAll('.bio-node.selected'))
  .map(node => node.getAttribute('data-node-id'));

describe('focusNode', () => {
  it('selects the node a message points at, and only that node', async () => {
    const ref = createRef<WorkflowCanvasRef>();
    const view = render(<WorkflowCanvas ref={ref} nodes={nodes} edges={[]} objectInfo={objectInfo}
      workflowId="focus" workflowName="Focus" onNodesChange={vi.fn()} onEdgesChange={vi.fn()}
      onPushHistory={vi.fn()} snapToGrid={false} showMinimap={false} />);
    await screen.findByText('Second');

    act(() => ref.current?.focusNode('second'));
    await waitFor(() => expect(selected(view.container)).toEqual(['second']));

    act(() => ref.current?.focusNode('first'));
    await waitFor(() => expect(selected(view.container)).toEqual(['first']));

    act(() => ref.current?.focusNode('missing'));
    expect(selected(view.container)).toEqual(['first']);
  });
});
