// A text a step needs says "Required" while it is empty, and Issues names it
// before the run. A step says itself which of its texts may stay empty
// (`may_be_empty` in its declaration); its default does not say it.
import { readdirSync, readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import ParamControl from '../components/canvas/ParamControl';
import WorkflowDoctorModal from '../components/modals/WorkflowDoctorModal';
import { checkGraph } from '../features/issues/graphChecks';
import { gatedBlockers } from '../features/issues/useRunGate';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import { setLanguage } from '../i18n';
import type { InputSpec, ObjectInfo, Workflow, WorkflowEdge, WorkflowNode } from '../types';

const catalogue = normalizeObjectInfo(rawMetadata);
const specOf = (type: string, input: string): InputSpec => catalogue[type].input_types!.required![input];

beforeEach(async () => { await setLanguage('en'); });
afterEach(cleanup);

function step(type: string, params: Record<string, unknown>): WorkflowNode {
  return { id: 'step', type, position: [0, 0], params } as WorkflowNode;
}

/** Input and message of every issue of one step of *type*, in a catalogue that knows only its texts. */
function issuesOf(spec: InputSpec, params: Record<string, unknown>, section: 'required' | 'optional' = 'required') {
  const objectInfo = {
    asks: { id: 'asks', display_name: 'Asks', category: 'X', input_types: { [section]: { text: spec } }, return_types: [], return_names: [] },
  } as ObjectInfo;
  return checkGraph({ nodes: [step('asks', params)], edges: [] }, objectInfo)
    .map(issue => [issue.input, issue.severity, issue.message.key]);
}

const NAMED = [['text', 'warning', 'issues.emptyField']];

describe.each(['node', 'inspector'] as const)('an empty text field, in the %s', variant => {
  const show = (spec: InputSpec, value: unknown, optional = false) => {
    const onCommit = vi.fn();
    const control = (shown: unknown) => (
      <ParamControl variant={variant} pKey="text" spec={spec} value={shown} optional={optional} onCommit={onCommit} />
    );
    const view = render(control(value));
    const field = () => view.container.querySelector<HTMLInputElement | HTMLTextAreaElement>('input, textarea')!;
    return {
      field,
      type: (text: string) => {
        fireEvent.focus(field());
        fireEvent.change(field(), { target: { value: text } });
        fireEvent.blur(field());
        view.rerender(control(text));
      },
    };
  };

  it.each([
    ['with the default ""', { type: 'STRING', default: '' }],
    ['of several lines', { type: 'STRING', default: '', multiline: true }],
    ['with several values', { type: 'STRING', default: '', multiple: true }],
    ['without a default', { type: 'STRING' }],
    ['of HTTP Request, its address', specOf('http_request', 'url')],
  ] as Array<[string, InputSpec]>)('says Required when the step needs it: one %s', (_name, spec) => {
    const { field, type } = show(spec, '');
    expect(field()).toHaveAttribute('placeholder', 'Required');
    expect(field()).toHaveAttribute('aria-required', 'true');
    // Not red before somebody has touched it.
    expect(field()).not.toHaveAttribute('aria-invalid');
    type('https://example.org');
    expect(field()).not.toHaveAttribute('aria-invalid');
    type('');
    expect(field()).toHaveAttribute('aria-invalid', 'true');
  });

  it.each([
    ['that may be empty', { type: 'STRING', default: '', may_be_empty: true }, false],
    ['that may be empty and has no default', { type: 'STRING', may_be_empty: true }, false],
    ['of Filter Rows, its value', specOf('filter_rows', 'value'), false],
    ['that is optional', { type: 'STRING', default: '' }, true],
  ] as Array<[string, InputSpec, boolean]>)('says nothing about one %s', (_name, spec, optional) => {
    const { field, type } = show(spec, '', optional);
    type('case');
    type('');
    expect(field()).not.toHaveAttribute('placeholder', 'Required');
    expect(field()).not.toHaveAttribute('aria-required');
    expect(field()).not.toHaveAttribute('aria-invalid');
  });

  it('takes a space for a text: a separator or a pattern can be one', () => {
    const { field, type } = show({ type: 'STRING', default: '' }, '');
    type(' ');
    expect(field()).not.toHaveAttribute('aria-invalid');
  });

  it('does not take a space for the path of a file', () => {
    const { field, type } = show({ type: 'STRING', default: '', accept: '.fastq' }, '');
    type(' ');
    expect(field()).toHaveAttribute('aria-invalid', 'true');
  });
});

describe('Issues', () => {
  it('names an empty required text once, whether it holds nothing or an empty text', () => {
    expect(issuesOf({ type: 'STRING', default: '' }, {})).toEqual(NAMED);
    expect(issuesOf({ type: 'STRING', default: '' }, { text: '' })).toEqual(NAMED);
    expect(issuesOf({ type: 'STRING' }, { text: '' })).toEqual(NAMED);
  });

  it('says nothing about a text that is there, that may be empty, that is optional, or that has a default', () => {
    expect(issuesOf({ type: 'STRING', default: '' }, { text: 'x' })).toEqual([]);
    expect(issuesOf({ type: 'STRING', default: '' }, { text: ' ' })).toEqual([]);
    expect(issuesOf({ type: 'STRING', default: '' }, { text: 0 })).toEqual([]);
    expect(issuesOf({ type: 'STRING', default: '', may_be_empty: true }, { text: '' })).toEqual([]);
    expect(issuesOf({ type: 'STRING', default: '', may_be_empty: true }, {})).toEqual([]);
    expect(issuesOf({ type: 'STRING', may_be_empty: true }, { text: '' })).toEqual([]);
    expect(issuesOf({ type: 'STRING', default: '' }, { text: '' }, 'optional')).toEqual([]);
    expect(issuesOf({ type: 'STRING', default: 'pass, fail' }, { text: '' })).toEqual([]);
  });

  it('says nothing about a choice whose empty value is one of its choices', () => {
    expect(issuesOf({ type: 'STRING', default: '', options: ['', 'bed12'] }, { text: '' })).toEqual([]);
  });

  it('says nothing about a text that a link brings', () => {
    const nodes = [{ ...step('string_primitive', { value: '' }), id: 'from' }, step('http_request', { url: '' })];
    const edges = [{ id: 'e', from: { node: 'from', output: 'value' }, to: { node: 'step', input: 'url' } }] as WorkflowEdge[];
    expect(checkGraph({ nodes, edges }, catalogue)).toEqual([]);
  });

  it('names an empty text behind an open port of a subgraph at the port, and not one that may be empty', () => {
    const port = (type: string, input: string) => ({
      ...step('subgraph', {
        workflow: { nodes: [{ ...step(type, { [input]: '', table: 't.csv', column: 'sample' }), id: 'inner' }], edges: [] },
        input_ports: [{ name: 'in', innerNodeId: 'inner', innerSlot: input }], output_ports: [],
      }), id: 'group',
    });
    const asks = checkGraph({ nodes: [port('http_request', 'url')], edges: [] }, catalogue);
    expect(asks.map(issue => [issue.nodeId, issue.input, issue.severity, issue.message.key]))
      .toEqual([['group', 'in', 'warning', 'issues.connectPort']]);
    expect(gatedBlockers(asks)).toEqual([]);
    expect(checkGraph({ nodes: [port('filter_rows', 'value')], edges: [] }, catalogue)).toEqual([]);
  });

  it('names the address of HTTP Request, not the value of Filter Rows, and never stops the run for it', () => {
    const asks = checkGraph({ nodes: [step('http_request', { url: '' })], edges: [] }, catalogue);
    expect(asks.map(issue => [issue.input, issue.severity, issue.message.key])).toEqual([['url', 'warning', 'issues.emptyField']]);
    expect(gatedBlockers(asks)).toEqual([]);

    const filters = checkGraph({ nodes: [step('filter_rows', { table: 't.csv', column: 'sample', value: '' })], edges: [] }, catalogue);
    expect(filters.filter(issue => issue.input === 'value')).toEqual([]);
  });

  it('is a warning in the Workflow doctor as well', () => {
    const workflow = { id: 'w', name: 'W', nodes: [step('http_request', { url: '' })], edges: [] } as unknown as Workflow;
    render(<WorkflowDoctorModal workflow={workflow} objectInfo={catalogue} onClose={vi.fn()} onJumpToNode={vi.fn()} />);
    expect(screen.getByText(/^HTTP Request: required input/)).toBeInTheDocument();
    // The other one is that nothing reads what the step gives.
    expect(screen.getByText('2 warnings')).toBeInTheDocument();
    expect(screen.queryByText(/ errors?$/)).not.toBeInTheDocument();
  });
});

describe('the shipped templates', () => {
  const folder = resolve(process.cwd(), '../templates');
  const templates = readdirSync(folder).filter(name => name.endsWith('.json')).map(name => ({
    name, workflow: JSON.parse(readFileSync(join(folder, name), 'utf8')) as { nodes: WorkflowNode[]; edges: WorkflowEdge[] },
  }));
  const emptyTexts = (objectInfo: ObjectInfo) => templates.flatMap(({ name, workflow }) => checkGraph(workflow, objectInfo)
    .filter(issue => issue.message.key === 'issues.emptyField').map(issue => `${name} ${issue.nodeId}.${issue.input}`));

  it('get no warning about an empty text', () => {
    expect(templates.length).toBeGreaterThan(20);
    expect(emptyTexts(catalogue)).toEqual([]);
  });

  it('would get one if their steps did not say which texts may be empty', () => {
    const silent = structuredClone(catalogue);
    for (const meta of Object.values(silent)) {
      for (const spec of Object.values(meta.input_types?.required ?? {})) delete spec.may_be_empty;
    }
    expect(emptyTexts(silent)).not.toEqual([]);
  });
});
