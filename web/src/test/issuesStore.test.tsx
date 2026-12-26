import { render, renderHook } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import linuxOnly from '../../../tests/fixtures/linux_only_steps.json';
import i18n from '../i18n';
import {
  GRAPH_CHECK_DELAY_MS, blockerCountAtom, graphIssuesAtom, hostIssues, issueCountAtom, issueSourcesAtom,
  issuesAtom, issuesForNodeAtomFamily, linuxOnlyTextOf, missingToolNodeIdsAtom, missingToolsOf, recheckGraph, toolIssues,
  useIssueSources, useNodeIssues, type IssueSources,
} from '../features/issues/issuesStore';
import { nodeParamsHash } from '../features/runFeedback/runResults';
import { hostStatusAtom } from '../state/runAtoms';
import { canvasRunScopeAtom, setRuns } from '../state/runs';
import type { HostStatus, ObjectInfo, ResolveReport, RunRecord, Workflow } from '../types';

const store = getDefaultStore();

const objectInfo: ObjectInfo = {
  reader: { id: 'reader', display_name: 'Reader', category: 'IO', return_types: ['FASTQ'], return_names: ['reads'] },
  fastp: {
    id: 'fastp', display_name: 'fastp', category: 'QC', required_conda_packages: ['fastp>=0.23'],
    input_types: { required: { reads: { type: 'FASTQ' } } }, return_types: ['FASTQ'], return_names: ['trimmed'],
  },
  multiqc: { id: 'multiqc', display_name: 'MultiQC', category: 'QC', requires_external_tools: ['multiqc'] },
};

function flow(edges: Workflow['edges'] = [], params: Record<string, unknown> = {}): Workflow {
  return {
    id: 'wf-issues', version: '2.0', app: 'bionodulo', name: 'QC', description: '', outputs: {},
    nodes: [
      { id: 'src', type: 'reader', position: [0, 0], params: {} },
      { id: 'trim', type: 'fastp', position: [300, 0], params, ui: { title: 'Trim' } },
      { id: 'report', type: 'multiqc', position: [600, 0], params: {} },
    ],
    edges,
  };
}

const LINK = { id: 'e1', from: { node: 'src', output: 'reads' }, to: { node: 'trim', input: 'reads' } };

function report(patch: Partial<ResolveReport> = {}): ResolveReport {
  return {
    missing_nodes: [], missing_executables: [], missing_packages: [], missing_r_packages: [], required_packages: [],
    env_id: 'env-1', env_ready: false, execution_ready: false, installable: true, errors: [], has_issues: true, summary: '',
    ...patch,
  };
}

const host: HostStatus = {
  ready: false,
  checks: {
    pixi: { available: false, path: null, required: true, auto_installable: true, description: '' },
    python3: { available: false, path: null, required: true, auto_installable: false, description: '' },
    node: { available: false, path: null, required: false, auto_installable: false, description: '' },
  },
  missing_required: ['pixi', 'python3'],
  missing_optional: ['node'],
  message: '',
};

function publish(patch: Partial<IssueSources>): void {
  const sources: IssueSources = { workflow: flow(), objectInfo, resolveReport: null, localHost: true, hostChecks: true, ...patch };
  store.set(issueSourcesAtom, sources);
  store.set(canvasRunScopeAtom, { workflow: sources.workflow, editorMode: false, cloudSources: new Map() });
}

function failedRun(workflow: Workflow, status: RunRecord['status'] = 'error'): RunRecord {
  return {
    run_id: 'r1', workflow_id: workflow.id, workflow_name: 'QC', status, execution_plan: ['src', 'trim'],
    node_statuses: status === 'error'
      ? [{ node_id: 'src', status: 'completed' }, { node_id: 'trim', status: 'error', error: 'Execution failed for trim: adapter not found' }]
      : [],
    node_outputs: {}, previews: {}, artifacts: {}, node_params_hash: Object.fromEntries(workflow.nodes.map(node => [node.id, nodeParamsHash(node)])),
  };
}

beforeEach(() => {
  store.set(graphIssuesAtom, { workflowId: null, issues: [] });
  store.set(hostStatusAtom, null);
  setRuns([]);
});

afterEach(() => {
  store.set(issueSourcesAtom, { workflow: null, objectInfo: {}, resolveReport: null, localHost: false, hostChecks: false });
  store.set(canvasRunScopeAtom, { workflow: null, editorMode: false, cloudSources: new Map() });
  vi.useRealTimers();
});

describe('the issue list', () => {
  it('merges the four sources in section order, each problem once', () => {
    publish({
      resolveReport: report({
        missing_executables: [{ name: 'multiqc', conda_package: 'multiqc', node_types: ['multiqc'], message: '' }],
        // Named twice by the report: as a program and as a package of the environment.
        required_packages: ['multiqc', 'fastp>=0.23'],
      }),
    });
    store.set(hostStatusAtom, host);
    recheckGraph(flow(), objectInfo);
    setRuns([failedRun(flow())]);

    expect(store.get(issuesAtom).map(issue => [issue.kind, issue.title, issue.message.key, issue.neededBy ?? null])).toEqual([
      ['connection', 'Trim', 'issues.connect', null],
      ['tools', 'multiqc', 'issues.tools.program', ['MultiQC']],
      ['tools', 'fastp', 'issues.tools.environment', ['Trim']],
      ['host', 'pixi', 'issues.host.missing', null],
      ['host', 'python3', 'issues.host.missingManual', null],
      ['run', 'Trim', 'issues.run.failed', null],
    ]);
    expect(store.get(issueCountAtom)).toBe(6);
    expect(store.get(blockerCountAtom)).toBe(1);
    const [, multiqc, , pixi, python, run] = store.get(issuesAtom);
    expect(multiqc).toMatchObject({ nodeId: 'report', fix: { commandId: 'issues.installEnvironment' } });
    expect(pixi.fix).toEqual({ labelKey: 'issues.fix.installTool', commandId: 'issues.installHostTool', args: { tool: 'pixi' } });
    expect(python.fix).toBeUndefined();
    expect(run).toMatchObject({ detail: 'adapter not found', runId: 'r1', stale: false });
  });

  it('drops the input from the list as soon as it is connected', () => {
    publish({ workflow: flow() });
    recheckGraph(flow(), objectInfo);
    expect(store.get(blockerCountAtom)).toBe(1);
    expect(store.get(issuesForNodeAtomFamily('trim')).map(issue => issue.input)).toEqual(['reads']);

    publish({ workflow: flow([LINK]) });
    recheckGraph(flow([LINK]), objectInfo);
    expect(store.get(issuesAtom)).toEqual([]);
    expect(store.get(issuesForNodeAtomFamily('trim'))).toEqual([]);
  });

  it('checks the graph a moment after an edit, and at once when another workflow comes on screen', () => {
    vi.useFakeTimers();
    const resolve = vi.fn(async () => null);
    const props = (workflow: Workflow) => ({ workflow, objectInfo, resolveReport: null, localHost: true, hostChecks: true, resolve });
    const { rerender } = renderHook(sources => useIssueSources(sources), { initialProps: props(flow()) });
    expect(store.get(blockerCountAtom)).toBe(1);

    rerender(props(flow([LINK])));
    expect(store.get(blockerCountAtom)).toBe(1);
    vi.advanceTimersByTime(GRAPH_CHECK_DELAY_MS);
    expect(store.get(blockerCountAtom)).toBe(0);

    rerender(props({ ...flow(), id: 'wf-other' }));
    expect(store.get(blockerCountAtom)).toBe(1);
  });

  it('keeps a failure of the last run, dims it once its node is edited, and drops it when the next run starts', () => {
    publish({ workflow: flow([LINK]) });
    setRuns([failedRun(flow([LINK]))]);
    expect(store.get(issuesAtom).map(issue => [issue.kind, issue.stale])).toEqual([['run', false]]);

    const edited = flow([LINK], { qualified_quality: 20 });
    publish({ workflow: edited });
    expect(store.get(issuesAtom).map(issue => [issue.kind, issue.stale])).toEqual([['run', true]]);

    setRuns([{ ...failedRun(edited, 'running'), run_id: 'r2' }, failedRun(flow([LINK]))]);
    expect(store.get(issuesAtom)).toEqual([]);
  });

  it('marks a subgraph node for an issue inside it, and the port only on the node itself', () => {
    const inner = { nodes: [{ id: 'trim', type: 'fastp', position: [0, 0] as [number, number], params: {} }], edges: [] };
    const workflow: Workflow = {
      ...flow(), nodes: [{ id: 'sub', type: 'subgraph', position: [0, 0], params: { workflow: inner, input_ports: [], output_ports: [] } }],
      edges: [],
    };
    publish({ workflow });
    recheckGraph(workflow, objectInfo);
    expect(store.get(issuesForNodeAtomFamily('sub')).map(issue => [issue.nodeId, issue.path])).toEqual([['trim', ['sub']]]);
    expect(store.get(issuesForNodeAtomFamily('sub.trim')).map(issue => issue.input)).toEqual(['reads']);
  });

  it('lists tools and this computer only where the workflow runs on this computer', () => {
    publish({ resolveReport: report({ missing_executables: [{ name: 'multiqc', conda_package: 'multiqc', node_types: ['multiqc'], message: '' }] }), localHost: false, hostChecks: false });
    store.set(hostStatusAtom, host);
    expect(store.get(issuesAtom)).toEqual([]);
    expect(store.get(missingToolNodeIdsAtom).size).toBe(0);
  });
});

describe('tool issues', () => {
  it('says nothing for a ready report, and one row for an environment that is not installed', () => {
    expect(toolIssues(report({ env_ready: true, execution_ready: true, has_issues: false }), flow(), objectInfo)).toEqual([]);
    expect(toolIssues(report({ has_issues: false }), flow(), objectInfo).map(issue => issue.message.key))
      .toEqual(['issues.tools.environmentMissing']);
  });

  it('offers no fix when nothing can be installed from here, and keeps what the check said', () => {
    const issues = toolIssues(report({
      installable: false,
      missing_nodes: [{ node_type: 'multiqc', git_url: '', git_commit: '', requirements: [], message: '' }],
      errors: ['declarative CWL runtime is not ready'],
    }), flow(), objectInfo);
    expect(issues.map(issue => [issue.message.key, issue.fix ?? null, issue.detail ?? null])).toEqual([
      ['issues.tools.nodeType', null, null],
      ['issues.tools.checkFailed', null, 'declarative CWL runtime is not ready'],
    ]);
  });

  it('says which tools this Mac cannot get, once each, and offers no installation', () => {
    const issues = toolIssues(report({
      installable: false, required_packages: ['fastp', 'multiqc', 'python'], refused_tools: [['fastp 0.24.0'], ['multiqc 1.25', 'python 3.12.*']],
      missing_executables: [
        { name: 'fastp', conda_package: 'fastp', node_types: ['fastp'], message: '' },
        { name: 'other', conda_package: 'other', node_types: ['fastp'], message: '' },
      ],
    }), flow(), objectInfo);
    expect(issues.map(issue => [issue.title, issue.message.key, issue.fix ?? null])).toEqual([
      ['fastp 0.24.0', 'issues.tools.notOnMac', null],
      ['multiqc 1.25 + python 3.12.*', 'issues.tools.notOnMac', null],
      ['other', 'issues.tools.program', null],
    ]);
    expect(issues.map(issue => issue.nodeId)).toEqual(['trim', 'report', 'trim']);
  });

  describe('of a step that this Mac cannot run', () => {
    const inner = { nodes: [{ id: 'code', type: 'python_code', position: [0, 0], params: {} }], edges: [] };
    const workflow: Workflow = {
      ...flow(),
      nodes: [
        ...flow().nodes,
        { id: 'code', type: 'python_code', position: [0, 300], params: {}, ui: { title: 'Clean table' } },
        { id: 'group', type: 'subgraph', position: [300, 300], params: { workflow: inner, input_ports: [], output_ports: [] } },
      ] as Workflow['nodes'],
    };
    const info: ObjectInfo = {
      ...objectInfo,
      python_code: { id: 'python_code', display_name: 'Python Code', category: 'data', required_conda_packages: ['python', 'fastp'] },
    };
    const step = (node_id: string, patch = {}) => ({ node_id, node_type: 'python_code', reason: linuxOnly.reason, message: linuxOnly.message, ...patch });

    it('gives each its row, with the sentence and no installation, and leaves it out of who needs a tool', () => {
      const issues = toolIssues(report({ linux_only_steps: [step('code'), step('group/code')], required_packages: ['fastp'] }), workflow, info);
      expect(issues.map(issue => [issue.title, issue.message.key, issue.nodeId, issue.path ?? null, issue.fix?.commandId ?? null])).toEqual([
        ['Clean table', 'issues.tools.linuxOnlySandbox', 'code', null, null],
        ['Python Code', 'issues.tools.linuxOnlySandbox', 'code', ['group'], null],
        ['fastp', 'issues.tools.environment', 'trim', null, 'issues.installEnvironment'],
      ]);
      expect(new Set(issues.map(issue => issue.id)).size).toBe(3);
      expect(issues[2].neededBy).toEqual(['Trim']);
    });

    it('stays when all other tools are installed, and is marked on the canvas with the reason', () => {
      const installed = report({ linux_only_steps: [step('group/code')], env_ready: true, rest_ready: true, installable: false });
      expect(toolIssues(installed, workflow, info)).toHaveLength(1);
      publish({ workflow, objectInfo: info, resolveReport: installed });
      expect([...store.get(missingToolNodeIdsAtom)]).toEqual(['group.code']);
      expect(linuxOnlyTextOf('group.code')).toEqual({ key: 'issues.tools.linuxOnlySandbox' });
      expect(linuxOnlyTextOf('code')).toBeNull();
    });

    it('says the sentence of the engine, in the words of the editor where it knows the reason', () => {
      expect(i18n.t('issues.tools.linuxOnlySandbox')).toBe(linuxOnly.message);
      const own = step('code', { reason: 'it reads /proc', message: 'This step runs only on Linux, because it reads /proc.' });
      const [issue] = toolIssues(report({ linux_only_steps: [own] }), workflow, info);
      expect(i18n.t(issue.message.key, issue.message.values)).toBe(own.message);
    });
  });

  it('says what to do about a Python package, which an install of the environment does not bring', () => {
    const issues = toolIssues(report({
      missing_packages: [{ name: 'pandas', source: 'pip', node_types: ['fastp'], message: 'Install it with: python -m pip install -r requirements.txt' }],
      required_packages: ['fastp'],
    }), flow(), objectInfo);
    expect(issues.map(issue => [issue.title, issue.fix?.commandId ?? null, issue.detail ?? null])).toEqual([
      ['pandas', null, 'Install it with: python -m pip install -r requirements.txt'],
      ['fastp', 'issues.installEnvironment', null],
    ]);
  });

  it('says what to do about an R package that no installation brings, before and after one', () => {
    const lost = { name: 'myPlots', source: 'cran', node_types: ['fastp'], message: "Name it in REQUIRED_CONDA_PACKAGES of fastp, for example 'r-myplots'.", installable: false };
    const known = { name: 'ggplot2', source: 'cran', node_types: ['multiqc'], message: 'R package', installable: true };
    const rows = (patch: Partial<ResolveReport>) => toolIssues(report(patch), flow(), objectInfo)
      .map(issue => [issue.title, issue.fix?.commandId ?? null, issue.detail ?? null]);
    expect(rows({ missing_r_packages: [lost, known] })).toEqual([
      ['myPlots', null, lost.message],
      ['ggplot2', 'issues.installEnvironment', null],
    ]);
    expect(rows({ missing_r_packages: [lost], env_ready: true, installable: false })).toEqual([['myPlots', null, lost.message]]);
  });

  it('outlines the nodes that need a missing tool and names the tools for the tooltip', () => {
    publish({ resolveReport: report({ missing_packages: [{ name: 'pandas', source: 'pip', node_types: ['fastp'], message: '' }] }) });
    expect([...store.get(missingToolNodeIdsAtom)]).toEqual(['trim']);
    expect(missingToolsOf('trim')).toEqual(['pandas']);
    expect(missingToolsOf('report')).toEqual([]);
  });

  it('finds a tool used only inside a subgraph: its row is needed by the inner node and locates it there', () => {
    const inner = { nodes: [{ id: 'qc', type: 'multiqc', position: [0, 0] as [number, number], params: {}, ui: { title: 'Summary' } }], edges: [] };
    const deeper = {
      nodes: [{ id: 'deep', type: 'subgraph', position: [0, 0] as [number, number], params: { workflow: inner, input_ports: [], output_ports: [] } }],
      edges: [],
    };
    const workflow: Workflow = {
      ...flow(),
      nodes: [{ id: 'sub', type: 'subgraph', position: [0, 0], params: { workflow: deeper, input_ports: [], output_ports: [] } }],
    };
    const missing = report({ missing_executables: [{ name: 'multiqc', conda_package: 'multiqc', node_types: ['multiqc'], message: '' }] });
    const [row] = toolIssues(missing, workflow, objectInfo);
    expect([row.title, row.neededBy, row.nodeId, row.path]).toEqual(['multiqc', ['Summary'], 'qc', ['sub', 'deep']]);
    // Packages of the environment are found inside subgraphs too.
    const env = toolIssues(report({ required_packages: ['fastp>=0.23'] }), {
      ...workflow, nodes: [{ id: 'sub', type: 'subgraph', position: [0, 0], params: {
        workflow: { nodes: [{ id: 'trim', type: 'fastp', position: [0, 0], params: {}, ui: { title: 'Trim' } }], edges: [] },
        input_ports: [], output_ports: [],
      } }],
    }, objectInfo);
    expect(env.map(issue => [issue.title, issue.neededBy, issue.path])).toEqual([['fastp', ['Trim'], ['sub']]]);

    publish({ workflow, resolveReport: missing });
    // The canvas draws the inner node under its canvas id.
    expect([...store.get(missingToolNodeIdsAtom)]).toEqual(['sub.deep.qc']);
    expect(missingToolsOf('sub.deep.qc')).toEqual(['multiqc']);
  });

  it('says an environment that is installed is not ready, without calling its packages missing', () => {
    const issues = toolIssues(report({ env_ready: true, has_issues: false, required_packages: ['fastp>=0.23'] }), flow(), objectInfo);
    expect(issues.map(issue => [issue.message.key, issue.title])).toEqual([['issues.tools.environmentNotReady', '']]);
  });
});

describe('the issues of one node', () => {
  it('keeps its atom while a node shows it and lets it go when the last one does', () => {
    publish({ workflow: flow() });
    recheckGraph(flow(), objectInfo);
    function Mark({ id }: { id: string }) {
      return <span>{useNodeIssues(id).map(issue => issue.input).join(',')}</span>;
    }
    const first = render(<><Mark id="trim" /><Mark id="trim" /></>);
    const shown = issuesForNodeAtomFamily('trim');
    expect(first.container.textContent).toBe('readsreads');
    first.rerender(<Mark id="trim" />);
    // One node still shows it: the same atom.
    expect(issuesForNodeAtomFamily('trim')).toBe(shown);
    first.unmount();
    // Nothing shows it any more: a later node of that id starts afresh.
    expect(issuesForNodeAtomFamily('trim')).not.toBe(shown);
  });
});

describe('host issues', () => {
  it('lists the required programs a host lacks, and nothing for a ready host', () => {
    expect(hostIssues(host).map(issue => issue.title)).toEqual(['pixi', 'python3']);
    expect(hostIssues({ ...host, ready: true })).toEqual([]);
    expect(hostIssues(null)).toEqual([]);
  });
});
