import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useState, type RefObject } from 'react';
import { beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import type { WorkflowEdge, WorkflowNode } from '../types';
import WorkflowCanvas from '../components/canvas/WorkflowCanvas';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import { installTestCommands } from './helpers/commands';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import { getDefaultStore } from 'jotai';

// Keep the canvas off the network: settings fall back to localStorage
// defaults, preview/table fetches never fire for this fixture.
vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

const store = getDefaultStore();

function innerNode(id: string): WorkflowNode {
  return { id, type: 'python_code', position: [0, 0], params: {} };
}

function makeWorkflow() {
  const sub: WorkflowNode = {
    id: 'sub1',
    type: 'subgraph',
    position: [300, 100],
    params: {
      workflow: {
        version: '2.0',
        app: 'bionodulo',
        name: 'Sub',
        description: '',
        nodes: [innerNode('innerX'), innerNode('innerY')],
        edges: [
          { id: 'e-xy', from: { node: 'innerX', output: 'result' }, to: { node: 'innerY', input: 'data' } },
        ],
        groups: [],
        outputs: {},
      },
      input_ports: [{ name: 'in__innerX__data', type: 'ANY', innerNodeId: 'innerX', innerSlot: 'data' }],
      output_ports: [{ name: 'out__innerY__result', type: 'ANY', innerNodeId: 'innerY', innerSlot: 'result' }],
    },
    ui: { title: 'My Sub' },
  };
  const nodes: WorkflowNode[] = [
    { id: 'inputA', type: 'python_code', position: [0, 100], params: {} },
    sub,
  ];
  const edges: WorkflowEdge[] = [
    { id: 'e1', from: { node: 'inputA', output: 'out' }, to: { node: 'sub1', input: 'in__innerX__data' } },
  ];
  return { nodes, edges };
}

function CanvasHarness({ canvasRef }: { canvasRef: RefObject<WorkflowCanvasRef | null> }) {
  const [wf, setWf] = useState(makeWorkflow);
  return (
    <WorkflowCanvas
      ref={canvasRef}
      nodes={wf.nodes}
      edges={wf.edges}
      objectInfo={{}}
      workflowId="wf-test"
      workflowName="Root Workflow"
      onNodesChange={(nodes) => setWf(prev => ({ ...prev, nodes }))}
      onEdgesChange={(edges) => setWf(prev => ({ ...prev, edges }))}
      onPushHistory={() => {}}
      snapToGrid={false}
      showMinimap={false}
    />
  );
}

describe('subgraph drill-down (canvas)', () => {
  beforeEach(() => {
    store.set(resetSubgraphNavAtom);
  });

  it('renders subgraph ports from params, enters on double-click, shows inner graph + IO panels, exits on Esc', async () => {
    // Escape is a command acting on the canvas the shell publishes.
    const canvasRef: RefObject<WorkflowCanvasRef | null> = { current: null };
    const commands = installTestCommands({ get canvas() { return canvasRef.current; } });
    onTestFinished(commands.dispose);
    render(<CanvasHarness canvasRef={canvasRef} />);

    // Parent view: the subgraph node's handles come from its port entries,
    // named after the inner ports they lead to, not by their stored names.
    const subNode = await screen.findByText('My Sub');
    expect(subNode).toBeInTheDocument();
    const subgraph = subNode.closest('.bio-node')!;
    expect([...subgraph.querySelectorAll('.bio-node-port-label')].map(label => label.textContent)).toEqual(['Data', 'Result']);
    expect(screen.queryByText('in__innerX__data')).toBeNull();

    // Double-click the subgraph node body to enter it (a double-click on the
    // title renames it instead).
    fireEvent.doubleClick(subNode.closest('.bio-node')!);

    // Breadcrumb shows the path; IO panels and inner nodes render.
    await screen.findByText('Root Workflow');
    expect(screen.getByText('My Sub')).toBeInTheDocument();
    expect(screen.getByText('Subgraph inputs')).toBeInTheDocument();
    expect(screen.getByText('Subgraph outputs')).toBeInTheDocument();
    await waitFor(() => {
      expect(document.querySelector('.bio-node[data-node-id="sub1.innerX"]')).not.toBeNull();
      expect(document.querySelector('.bio-node[data-node-id="sub1.innerY"]')).not.toBeNull();
    });
    // The parent-level node is gone from the inside view.
    expect(document.querySelector('.bio-node[data-node-id="inputA"]')).toBeNull();

    // Esc returns to the root workflow.
    fireEvent.keyDown(document.body, { key: 'Escape' });
    await waitFor(() => {
      expect(document.querySelector('.bio-node[data-node-id="sub1"]')).not.toBeNull();
      expect(document.querySelector('.bio-node[data-node-id="inputA"]')).not.toBeNull();
    });
    expect(screen.queryByText('Subgraph inputs')).not.toBeInTheDocument();
  });
});
