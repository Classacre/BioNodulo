import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { ReactFlowProvider, type Edge as RFEdge, type Node as RFNode } from '@xyflow/react';
import { createRef } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import '../i18n';
import i18next from 'i18next';
import { getDefaultStore } from 'jotai';
import CanvasTooltip, { TOOLTIP_IDLE_MS, describeCanvasTarget, placeTooltip, type CanvasLookup } from '../components/canvas/CanvasTooltip';
import type { GraphNode } from '../components/canvas/canvasModel';
import { issueSourcesAtom } from '../features/issues/issuesStore';
import { setSetting } from '../settings/store';
import type { NodeMetadata } from '../types';
import { typeColor } from '../utils/typeColors';

const store = getDefaultStore();

const meta: NodeMetadata = {
  id: 'fastp', display_name: 'fastp', category: 'qc',
  description: 'Trim and filter reads.\nA second line that the tooltip leaves out.',
  requires_external_tools: ['fastp', 'pigz'],
  input_types: {
    required: { reads: { type: 'FASTQ', description: 'Reads to trim' }, threads: { type: 'INT', default: 3, min: 1, max: 16 } },
    optional: { label: { type: 'STRING', label: 'Sample label', description: 'Name in the report' }, cut: { type: 'INT', min: 0 } },
  },
  return_names: ['trimmed'], return_types: ['FASTQ'],
};

function graph(overrides: Partial<GraphNode> = {}): GraphNode {
  return {
    id: 'qc', type: 'fastp', category: 'qc', width: 220, height: 0,
    inputs: [{ name: 'reads', type: 'FASTQ', connected: false }], outputs: [{ name: 'trimmed', type: 'FASTQ', connected: false }],
    params: {}, linkedParams: [], meta, color: '#64748b', muted: false, bypassed: false, collapsed: false, pinned: false,
    shape: 'round', title: 'Trim my reads', visualOnly: false, isSubgraph: false, ...overrides,
  };
}

const nodes: RFNode[] = [
  { id: 'qc', type: 'bio', position: { x: 0, y: 0 }, data: { g: graph({ linkedParams: ['label'] }), missingDependency: true } },
  { id: 'name', type: 'bio', position: { x: 0, y: 0 }, data: { g: graph({ id: 'name', title: 'Sample name' }) } },
];
const edges: RFEdge[] = [{ id: 'e', source: 'name', sourceHandle: 'value', target: 'qc', targetHandle: 'label' }];
const lookup: CanvasLookup = { node: id => nodes.find(node => node.id === id), edges: () => edges };

/** A node of the canvas as BioNode draws it: the attributes the tooltip reads. */
function nodeMarkup(): HTMLElement {
  const node = document.createElement('div');
  node.className = 'react-flow__node';
  node.dataset.id = 'qc';
  node.innerHTML = `
    <span data-node-title="">Trim my reads</span>
    <div class="bio-node-port"><div class="react-flow__handle target" data-port="in:reads" data-type="FASTQ"></div><span class="bio-node-port-label">reads</span></div>
    <div class="react-flow__handle source" data-port="out:trimmed" data-type="FASTQ"></div>
    <div data-widget="threads"><div class="react-flow__handle target" data-port="in:threads" data-type="INT"></div><span>threads</span></div>
    <div data-widget="label"><div class="react-flow__handle target" data-port="in:label" data-type="STRING"></div><span>Sample label</span></div>
    <div data-widget="cut"><div class="react-flow__handle target" data-port="in:cut" data-type="INT"></div><span>cut</span></div>`;
  return node;
}

const t = i18next.t.bind(i18next);
const textOf = (content: ReturnType<typeof describeCanvasTarget>) => {
  const { container } = render(<>{content}</>);
  return container;
};

afterEach(cleanup);

describe('what the canvas tooltip says', () => {
  const markup = nodeMarkup();
  const at = (selector: string) => markup.querySelector<HTMLElement>(selector)!;

  it('names a port as the node labels it, shows its type in words in the type colour and its description', () => {
    const tip = textOf(describeCanvasTarget(at('[data-port="in:reads"]'), lookup, t));
    expect(tip).toHaveTextContent('ReadsFASTQReads to trim');
    const badge = tip.querySelector<HTMLElement>('.canvas-tip-type')!;
    expect(badge).toHaveStyle({ background: typeColor('FASTQ') });

    expect(textOf(describeCanvasTarget(at('[data-port="out:trimmed"]'), lookup, t))).toHaveTextContent(/^TrimmedFASTQ$/);
    // The port's row, its label included, says the same.
    expect(textOf(describeCanvasTarget(at('.bio-node-port'), lookup, t))).toHaveTextContent('ReadsFASTQReads to trim');
  });

  it('says that an input takes several links, and how many it has', () => {
    const port = document.createElement('div');
    port.className = 'react-flow__node';
    port.dataset.id = 'qc';
    port.innerHTML = '<div class="react-flow__handle target" data-port="in:reads" data-type="FASTQ" data-gathers=""></div>';
    const into = (count: number): CanvasLookup => ({
      ...lookup, edges: () => Array.from({ length: count }, (_, index) => ({ id: `l${index}`, source: 'name', target: 'qc', targetHandle: 'reads' })),
    });
    const tip = (count: number) => textOf(describeCanvasTarget(port.firstElementChild as HTMLElement, into(count), t));
    expect(tip(0)).toHaveTextContent('Takes several links');
    expect(tip(1)).toHaveTextContent('Takes several links');
    expect(tip(3)).toHaveTextContent('3 links, in the order the Inspector lists them');
  });

  it('names every link that sets a parameter which gathers them, and one for any other', () => {
    const two: RFEdge[] = [...edges, { id: 'f', source: 'qc', sourceHandle: 'trimmed', target: 'qc', targetHandle: 'label' }];
    const gathers = { ...meta, input_types: { ...meta.input_types, optional: { label: { type: 'STRING', multiple: true } } } };
    const shown = (nodeMeta: NodeMetadata) => textOf(describeCanvasTarget(at('[data-widget="label"]'), {
      node: id => (id === 'qc' ? { ...nodes[0], data: { g: graph({ linkedParams: ['label'], meta: nodeMeta }) } } : nodes[1]), edges: () => two,
    }, t));
    expect(shown(gathers)).toHaveTextContent('Set by the link from Sample name (value)Set by the link from Trim my reads (trimmed)');
    expect(shown(meta)).not.toHaveTextContent('(trimmed)');
  });

  it('gives a title the tool\'s name, the first line of what it does, what it needs and that it is not installed', () => {
    const tip = textOf(describeCanvasTarget(at('[data-node-title]'), lookup, t));
    expect(tip).toHaveTextContent('Trim my reads');
    expect(tip).toHaveTextContent('fastp');
    expect(tip).toHaveTextContent('Trim and filter reads.');
    expect(tip).not.toHaveTextContent('second line');
    expect(tip).toHaveTextContent('Needs: fastp, pigz');
    expect(tip).toHaveTextContent('Needs tools that are not installed');
  });

  it('names the tools a node lacks when the dependency report names them', () => {
    store.set(issueSourcesAtom, {
      workflow: {
        id: 'wf', version: '2.0', app: 'bionodulo', name: 'QC', description: '', outputs: {}, edges: [],
        nodes: [{ id: 'qc', type: 'fastp', position: [0, 0], params: {} }],
      },
      objectInfo: { fastp: meta },
      resolveReport: {
        missing_nodes: [], missing_packages: [], missing_r_packages: [], required_packages: [], errors: [],
        missing_executables: [
          { name: 'fastp', conda_package: 'fastp', node_types: ['fastp'], message: '' },
          { name: 'pigz', conda_package: 'pigz', node_types: ['fastp'], message: '' },
        ],
        env_id: 'env', env_ready: false, execution_ready: false, installable: true, has_issues: true, summary: '',
      },
      localHost: true,
      hostChecks: true,
    });
    try {
      expect(textOf(describeCanvasTarget(at('[data-node-title]'), lookup, t)))
        .toHaveTextContent('Needs tools that are not installed: fastp, pigz');
    } finally {
      store.set(issueSourcesAtom, { workflow: null, objectInfo: {}, resolveReport: null, localHost: false, hostChecks: false });
    }
  });

  it('gives a parameter its label, raw name, description, default, range and the link that sets it', () => {
    const threads = textOf(describeCanvasTarget(at('[data-widget="threads"]'), lookup, t));
    expect(threads).toHaveTextContent('threads');
    expect(threads).toHaveTextContent('Default: 3');
    expect(threads).toHaveTextContent('Range: 1 to 16');

    const label = textOf(describeCanvasTarget(at('[data-widget="label"]'), lookup, t));
    expect(label.querySelector('.canvas-tip-key')).toHaveTextContent('label');
    expect(label).toHaveTextContent('Sample label');
    expect(label).toHaveTextContent('Name in the report');
    expect(label).toHaveTextContent('Set by the link from Sample name (value)');

    expect(textOf(describeCanvasTarget(at('[data-widget="cut"]'), lookup, t))).toHaveTextContent('At least 0');
    // The row's connection point is a port of its own: resting on it names the port and its type, in words.
    expect(textOf(describeCanvasTarget(at('[data-port="in:threads"]'), lookup, t))).toHaveTextContent(/^ThreadsWhole number/);
  });
});

describe('where the canvas tooltip goes', () => {
  const window = { width: 1000, height: 700 };

  it('sits centred above what it describes', () => {
    expect(placeTooltip({ left: 400, top: 300, width: 20, height: 10 }, { width: 100, height: 40 }, window)).toEqual({ left: 360, top: 252 });
  });

  it('goes below when there is no room above, and stays 8 px inside the window', () => {
    expect(placeTooltip({ left: 2, top: 10, width: 10, height: 10 }, { width: 100, height: 40 }, window)).toEqual({ left: 8, top: 28 });
    expect(placeTooltip({ left: 990, top: 690, width: 10, height: 10 }, { width: 100, height: 40 }, window)).toEqual({ left: 892, top: 642 });
  });
});

describe('the canvas tooltip on the canvas', () => {
  let host: HTMLDivElement;

  function mount() {
    host = document.createElement('div');
    host.append(nodeMarkup());
    document.body.append(host);
    const hostRef = createRef<HTMLDivElement>();
    (hostRef as { current: HTMLDivElement }).current = host;
    render(<ReactFlowProvider initialNodes={nodes} initialEdges={edges}><CanvasTooltip hostRef={hostRef} /></ReactFlowProvider>);
  }

  const rest = (selector: string, init: PointerEventInit = {}) => {
    fireEvent.pointerMove(host.querySelector(selector)!, init);
    act(() => { vi.advanceTimersByTime(TOOLTIP_IDLE_MS); });
  };

  beforeEach(() => {
    vi.useFakeTimers();
    setSetting('bionodulo.tooltipsEnabled', true);
  });
  afterEach(() => {
    cleanup();
    host.remove();
    vi.useRealTimers();
    setSetting('bionodulo.tooltipsEnabled', true);
  });

  it('shows once the pointer has rested for half a second, and goes when the pointer moves on', () => {
    mount();
    fireEvent.pointerMove(host.querySelector('[data-port="in:reads"]')!);
    act(() => { vi.advanceTimersByTime(TOOLTIP_IDLE_MS - 1); });
    expect(screen.queryByRole('tooltip')).toBeNull();
    act(() => { vi.advanceTimersByTime(1); });
    expect(screen.getByRole('tooltip')).toHaveTextContent('Reads to trim');

    fireEvent.pointerMove(host.querySelector('[data-widget="threads"]')!);
    expect(screen.queryByRole('tooltip')).toBeNull();
    act(() => { vi.advanceTimersByTime(TOOLTIP_IDLE_MS); });
    expect(screen.getByRole('tooltip')).toHaveTextContent('Range: 1 to 16');
  });

  it('shows one tooltip at a time and none with "Show tooltips" off', () => {
    mount();
    rest('[data-node-title]');
    expect(screen.getAllByRole('tooltip')).toHaveLength(1);

    setSetting('bionodulo.tooltipsEnabled', false);
    rest('[data-widget="label"]');
    expect(screen.queryByRole('tooltip')).toBeNull();
  });

  it('stays away while something is dragged or typed', () => {
    mount();
    rest('[data-node-title]', { buttons: 1 });
    expect(screen.queryByRole('tooltip')).toBeNull();

    host.dataset.dragDir = 'source';
    rest('[data-port="in:reads"]');
    expect(screen.queryByRole('tooltip')).toBeNull();
    delete host.dataset.dragDir;

    rest('[data-widget="label"]');
    expect(screen.getByRole('tooltip')).toBeInTheDocument();
    fireEvent.keyDown(window, { key: 'a' });
    expect(screen.queryByRole('tooltip')).toBeNull();
  });
});
