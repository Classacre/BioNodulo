import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import LeftRail from '../components/layout/LeftRail';
import IssuesPanel from '../features/issues/IssuesPanel';
import { graphIssuesAtom, issueSourcesAtom, recheckGraph } from '../features/issues/issuesStore';
import { nodeParamsHash } from '../features/runFeedback/runResults';
import { setLanguage } from '../i18n';
import { consoleFocusAtom } from '../features/runs/runDetail';
import { hostStatusAtom } from '../state/runAtoms';
import { canvasRunScopeAtom, setRuns } from '../state/runs';
import { openPanelsAtom } from '../state/layoutAtoms';
import { subgraphNavAtom } from '../state/subgraphNav';
import type { ObjectInfo, ResolveReport, RunRecord, Workflow } from '../types';
import { installTestCommands, type TestCommands } from './helpers/commands';

const install = vi.hoisted(() => ({ environment: vi.fn(async () => true), tool: vi.fn(async () => false) }));
vi.mock('../hooks/workflow/useDependencyInstall', async importOriginal => ({
  ...await importOriginal<typeof import('../hooks/workflow/useDependencyInstall')>(),
  installWorkflowEnvironment: install.environment,
  installHostTool: install.tool,
}));

const store = getDefaultStore();

const objectInfo: ObjectInfo = {
  reader: { id: 'reader', display_name: 'Reader', category: 'IO', return_types: ['FASTQ'], return_names: ['reads'] },
  fastp: {
    id: 'fastp', display_name: 'fastp', category: 'QC',
    input_types: { required: { reads: { type: 'FASTQ' }, adapter: { type: 'STRING' } } }, return_types: ['FASTQ'], return_names: ['trimmed'],
  },
};

const inner = { nodes: [{ id: 'qc', type: 'fastp', position: [0, 0] as [number, number], params: { adapter: 'A' } }], edges: [] };
const workflow: Workflow = {
  id: 'wf-test', version: '2.0', app: 'bionodulo', name: 'QC', description: '', outputs: {},
  nodes: [
    { id: 'src', type: 'reader', position: [0, 0], params: {} },
    { id: 'trim', type: 'fastp', position: [300, 0], params: {}, ui: { title: 'Trim reads with a long title that has to wrap inside the panel' } },
    { id: 'sub', type: 'subgraph', position: [600, 0], params: { workflow: inner, input_ports: [], output_ports: [] }, ui: { title: 'Nested' } },
  ],
  edges: [],
};

const report: ResolveReport = {
  missing_nodes: [], missing_packages: [], missing_r_packages: [], required_packages: [], errors: [],
  missing_executables: [{ name: 'fastp', conda_package: 'fastp', node_types: ['fastp'], message: '' }],
  env_id: 'env', env_ready: false, execution_ready: false, installable: true, has_issues: true, summary: '',
};

const failed: RunRecord = {
  run_id: 'r1', workflow_id: 'wf-test', workflow_name: 'QC', status: 'error', execution_plan: ['src'],
  node_statuses: [{ node_id: 'src', status: 'error', error: 'Execution failed for src: file reads.fq not found' }],
  node_outputs: {}, previews: {}, artifacts: {}, node_params_hash: { src: nodeParamsHash(workflow.nodes[0]) },
};

function publish(sources: { report?: ResolveReport | null } = {}) {
  store.set(issueSourcesAtom, { workflow, objectInfo, resolveReport: sources.report ?? null, localHost: true, hostChecks: true });
  store.set(canvasRunScopeAtom, { workflow, editorMode: false, cloudSources: new Map() });
  recheckGraph(workflow, objectInfo);
}

const sectionTitles = () => screen.getAllByRole('heading', { level: 3 }).map(heading => heading.textContent);

describe('the Issues panel', () => {
  let commands: TestCommands;
  const canvas = { focusNode: vi.fn(), getViewport: vi.fn(() => ({ x: 0, y: 0, scale: 1 })) };

  beforeEach(async () => {
    await setLanguage('en');
    commands = installTestCommands({ canvas: canvas as never, services: { getActiveWorkflow: () => workflow } });
    canvas.focusNode.mockClear();
    install.environment.mockClear();
    install.tool.mockClear();
  });

  afterEach(() => {
    commands.dispose();
    store.set(issueSourcesAtom, { workflow: null, objectInfo: {}, resolveReport: null, localHost: false, hostChecks: false });
    store.set(graphIssuesAtom, { workflowId: null, issues: [] });
    store.set(canvasRunScopeAtom, { workflow: null, editorMode: false, cloudSources: new Map() });
    store.set(hostStatusAtom, null);
    store.set(subgraphNavAtom, { owner: null, stack: [] });
    setRuns([]);
  });

  it('shows the whole of what the check says about a tool', () => {
    publish({ report: { ...report, missing_executables: [], installable: false, errors: ["Step 'a' names samtools 1.20"] } });
    render(<IssuesPanel onClose={vi.fn()} />);
    // A run's text is cut after a few lines, because its log holds the rest.
    expect(screen.getByText("Step 'a' names samtools 1.20")).not.toHaveClass('issue-detail');
  });

  it('says the workflow is ready to run when there is nothing to show', () => {
    store.set(issueSourcesAtom, { workflow: { ...workflow, nodes: [] }, objectInfo, resolveReport: null, localHost: true, hostChecks: true });
    render(<IssuesPanel onClose={vi.fn()} />);
    expect(screen.getByRole('status')).toHaveTextContent('No issues. Ready to run.');
    expect(screen.queryAllByRole('heading', { level: 3 })).toEqual([]);
  });

  it('lists the sections in order with their counts, leaving out the empty ones', () => {
    publish({ report });
    store.set(hostStatusAtom, {
      ready: false, message: '', missing_required: ['pixi'], missing_optional: ['node', 'R'],
      checks: { pixi: { available: false, path: null, required: true, auto_installable: true, description: '' } },
    });
    setRuns([failed]);
    render(<IssuesPanel onClose={vi.fn()} />);

    expect(sectionTitles()).toEqual(['Connections2', 'Values1', 'Missing tools1', 'This computer1', 'Last run1']);
    const connections = screen.getByRole('region', { name: /Connections/ });
    expect(within(connections).getByText('Trim reads with a long title that has to wrap inside the panel')).toHaveClass('issue-title');
    expect(within(connections).getAllByText('Connect Reads')).toHaveLength(2);
    expect(within(screen.getByRole('region', { name: /Values/ })).getByText('Set Adapter')).toBeInTheDocument();
    expect(screen.getByText('Optional, not found: node, R')).toBeInTheDocument();
    const tools = screen.getByRole('region', { name: /Missing tools/ });
    // The fastp inside the subgraph needs it too.
    expect(within(tools).getByText('Needed by Trim reads with a long title that has to wrap inside the panel, fastp')).toBeInTheDocument();
    const run = screen.getByRole('region', { name: /Last run/ });
    expect(within(run).getByText('file reads.fq not found')).toBeInTheDocument();
  });

  it('locates a node at its level, entering the subgraph that holds it', async () => {
    publish();
    render(<IssuesPanel onClose={vi.fn()} />);
    // A row of a node inside a subgraph says which subgraph holds it.
    const rows = within(screen.getByRole('region', { name: /Connections/ })).getAllByRole('listitem');
    expect(rows.map(row => row.querySelector('.issue-meta')?.textContent ?? null)).toEqual([null, 'In Nested']);

    fireEvent.click(within(screen.getByRole('region', { name: /Connections/ })).getAllByRole('button', { name: /Locate/ })[0]);
    await waitFor(() => expect(canvas.focusNode).toHaveBeenCalledWith('trim'));

    // The canvas draws the inner level once the navigation changes; the test plays it.
    const drawn = document.createElement('div');
    drawn.className = 'react-flow__node';
    drawn.dataset.id = 'sub.qc';
    drawn.getBoundingClientRect = () => ({ width: 200, height: 80 } as DOMRect);
    const inside = within(screen.getByRole('region', { name: /Connections/ })).getAllByRole('button', { name: /Locate/ })[1];
    fireEvent.click(inside);
    await waitFor(() => expect(store.get(subgraphNavAtom)).toEqual({ owner: 'wf-test', stack: [{ nodeId: 'sub', title: 'Nested' }] }));
    document.body.append(drawn);
    await waitFor(() => expect(canvas.focusNode).toHaveBeenLastCalledWith('sub.qc'));
    drawn.remove();
  });

  it('runs a Fix: installs the environment, or the program the computer lacks', async () => {
    publish({ report });
    store.set(hostStatusAtom, {
      ready: false, message: '', missing_required: ['pixi'], missing_optional: [],
      checks: { pixi: { available: false, path: null, required: true, auto_installable: true, description: '' } },
    });
    render(<IssuesPanel onClose={vi.fn()} />);

    fireEvent.click(screen.getByRole('button', { name: 'Install environment' }));
    await waitFor(() => expect(install.environment).toHaveBeenCalledWith(workflow));
    fireEvent.click(screen.getByRole('button', { name: 'Install pixi' }));
    await waitFor(() => expect(install.tool).toHaveBeenCalledWith('pixi'));
  });

  it('offers the log and the reason of a failed node, and dims it once the node was edited', async () => {
    publish();
    setRuns([failed]);
    const writeText = vi.fn(async () => undefined);
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
    render(<IssuesPanel onClose={vi.fn()} />);
    const run = screen.getByRole('region', { name: /Last run/ });

    fireEvent.click(within(run).getByRole('button', { name: /View log/ }));
    await waitFor(() => expect(store.get(consoleFocusAtom)).toMatchObject({ runId: 'r1', nodeId: 'src' }));
    fireEvent.click(within(run).getByRole('button', { name: /Copy/ }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('file reads.fq not found'));

    const edited = { ...workflow, nodes: [{ ...workflow.nodes[0], params: { path: 'other.fq' } }, ...workflow.nodes.slice(1)] };
    act(() => store.set(issueSourcesAtom, { workflow: edited, objectInfo, resolveReport: null, localHost: true, hostChecks: true }));
    expect(within(run).getByRole('listitem')).toHaveClass('is-stale');
    expect(within(run).getByText('Edited since this run')).toBeInTheDocument();
  });
});

describe('the Issues rail button', () => {
  let commands: TestCommands;

  beforeEach(async () => {
    await setLanguage('en');
    commands = installTestCommands();
  });

  afterEach(() => {
    commands.dispose();
    store.set(issueSourcesAtom, { workflow: null, objectInfo: {}, resolveReport: null, localHost: false, hostChecks: false });
    store.set(graphIssuesAtom, { workflowId: null, issues: [] });
  });

  it('is there only while there are issues, above Help, with a count in the colour of a blocker', () => {
    const { container } = render(<LeftRail />);
    expect(screen.queryByRole('button', { name: /^Issues/ })).toBeNull();

    act(() => {
      publish();
      commands.setContext({ hasIssues: true });
    });
    const button = screen.getByRole('button', { name: /^Issues/ });
    expect(button.querySelector('.rail-badge')).toHaveTextContent('3');
    expect(button.querySelector('.rail-badge')).toHaveAttribute('data-tone', 'danger');
    const labels = [...container.querySelectorAll('nav.left-rail button')].map(element => element.getAttribute('aria-label') ?? '');
    const issues = labels.findIndex(label => label.startsWith('Issues'));
    expect(labels.slice(issues + 1).map(label => label.split(' (')[0])).toEqual(['Help', 'Console', 'Account', 'Settings']);
    fireEvent.click(button);
    expect(commands.services.togglePanel).toHaveBeenCalledWith('issues');
  });

  it('counts what stops a run while anything does, the number on the Run button, and says what it counts', () => {
    render(<LeftRail />);
    act(() => {
      publish({ report });
      commands.setContext({ hasIssues: true });
    });
    // Three inputs nothing fills, and the tool this computer lacks.
    const button = screen.getByRole('button', { name: /^Issues/ });
    expect(button.querySelector('.rail-badge')).toHaveTextContent('3');
    expect(button.querySelector('.rail-badge')).toHaveAttribute('data-tone', 'danger');
    expect(button).toHaveAccessibleName('Issues. 3 issues stop a run, 1 more to look at');

    // Only the tool is left: the badge counts what there is to look at, in the plain colour.
    const linked: Workflow = {
      ...workflow,
      nodes: workflow.nodes.filter(item => item.id === 'src'),
    };
    act(() => {
      store.set(issueSourcesAtom, { workflow: linked, objectInfo, resolveReport: report, localHost: true, hostChecks: true });
      recheckGraph(linked, objectInfo);
    });
    expect(button.querySelector('.rail-badge')).toHaveTextContent('1');
    expect(button.querySelector('.rail-badge')).not.toHaveAttribute('data-tone');
    expect(button).toHaveAccessibleName('Issues. 1 issue to look at');
  });

  it('stays while the panel is open after the last issue is fixed', () => {
    render(<LeftRail />);
    act(() => {
      publish();
      commands.setContext({ hasIssues: true });
      store.set(openPanelsAtom, ['issues']);
    });
    expect(screen.getByRole('button', { name: /^Issues/ })).toBeInTheDocument();
    act(() => commands.setContext({ hasIssues: false }));
    expect(screen.getByRole('button', { name: /^Issues/ })).toHaveAttribute('aria-pressed', 'true');
    act(() => store.set(openPanelsAtom, []));
    expect(screen.queryByRole('button', { name: /^Issues/ })).toBeNull();
  });
});
