// A password or a key typed into a step is hidden wherever the editor shows
// it: on the node and in the inspector until its button is pressed, and as ***
// in the places that show a workflow as text.
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import type { GraphNode } from '../components/canvas/canvasModel';
import { describeCanvasTarget } from '../components/canvas/CanvasTooltip';
import ParamControl, { type ParamControlVariant } from '../components/canvas/ParamControl';
import { moveFieldFocus } from '../components/canvas/paramField';
import BulkParamModal from '../components/modals/BulkParamModal';
import ExportModal from '../components/modals/ExportModal';
import InspectorParams from '../features/inspector/InspectorParams';
import { inspectorSectionsAtom } from '../features/inspector/inspectorState';
import { valuePreview } from '../features/inspector/WorkflowOutline';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import i18n, { setLanguage } from '../i18n';
import type { InputSpec, NodeMetadata, ObjectInfo, Workflow, WorkflowNode } from '../types';
import { hideSecrets } from '../utils/secretInputs';

const saveToFile = vi.hoisted(() => vi.fn());
vi.mock('../utils', async importOriginal => ({ ...await importOriginal<typeof import('../utils')>(), saveToFile }));

const KEY = 'sk-live-0123456789';

const service: NodeMetadata = {
  id: 'service', display_name: 'Service', category: 'io',
  input_types: {
    required: { region: { type: 'STRING' } },
    optional: {
      api_key: { type: 'STRING', default: '', password: true },
      db_password: { type: 'STRING', default: 'example', password: true },
      pin: { type: 'STRING', password: true },
      key: { type: 'STRING' },
    },
  },
};
const catalogue: ObjectInfo = { service };
const step = (id: string, params: Record<string, unknown>, type = 'service'): WorkflowNode => ({ id, type, position: [0, 0], params });
const workflowOf = (...nodes: WorkflowNode[]): Workflow => (
  { id: 'wf', version: '2.0', app: 'BioNodulo', name: 'W', description: '', nodes, edges: [], outputs: {} });

beforeAll(() => setLanguage('en'));
beforeEach(() => { getDefaultStore().set(inspectorSectionsAtom, { required: true, optional: true, advanced: true }); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe.each<ParamControlVariant>(['node', 'inspector'])('a field for a key in the %s', variant => {
  function control(spec: InputSpec, value?: unknown) {
    const onCommit = vi.fn();
    render(
      <div className="bio-node-widgets">
        <ParamControl variant={variant} pKey="api_key" spec={spec} value={value} optional onCommit={onCommit} />
      </div>,
    );
    return { onCommit, button: screen.queryByRole('button'), field: document.querySelector<HTMLInputElement>('input, textarea')! };
  }

  it('is a password field until its button is pressed, and again after the next press', () => {
    const { field, button } = control({ type: 'STRING', password: true }, KEY);
    expect(field).toHaveAttribute('type', 'password');
    expect(field).toHaveAttribute('autocomplete', 'new-password');
    expect(field).toHaveAccessibleName('API key');
    expect(button).toHaveAccessibleName('Show API key');

    fireEvent.click(button!);
    expect(field).toHaveAttribute('type', 'text');
    expect(field).toHaveValue(KEY);
    expect(button).toHaveAccessibleName('Hide API key');

    fireEvent.click(button!);
    expect(field).toHaveAttribute('type', 'password');
  });

  it('stores what is typed as it is, and nothing when it is only shown', () => {
    const { onCommit, field, button } = control({ type: 'STRING', password: true }, 'old');
    act(() => field.focus());
    fireEvent.blur(field);
    fireEvent.click(button!);
    expect(onCommit).not.toHaveBeenCalled();
    act(() => field.focus());
    fireEvent.change(field, { target: { value: KEY } });
    fireEvent.blur(field);
    expect(onCommit).toHaveBeenCalledExactlyOnceWith(KEY);
  });

  it.each<[string, InputSpec]>([
    ['text of several lines', { type: 'STRING', multiline: true, password: true }],
    ['JSON', { type: 'JSON', password: true }],
    ['several values', { type: 'STRING', multiple: true, password: true }],
    ['a number', { type: 'INT', password: true }],
  ])('hides %s by the style of its frame', (_name, spec) => {
    const { field, button } = control(spec, 12);
    const frame = field.closest('.bio-secret-field')!;
    expect(frame).toHaveClass('is-hidden');
    fireEvent.click(button!);
    expect(frame).not.toHaveClass('is-hidden');
  });

  it('leaves every other field as it is', () => {
    const { field, button } = control({ type: 'STRING' }, 'eu-west-1');
    expect(field).toHaveAttribute('type', 'text');
    expect(button).toBeNull();
  });
});

it('is selected by Tab like any other text field of the node', () => {
  render(
    <div className="bio-node-widgets">
      <input aria-label="before" />
      <ParamControl variant="node" pKey="api_key" spec={{ type: 'STRING', password: true }} value={KEY} optional onCommit={vi.fn()} />
    </div>,
  );
  const select = vi.spyOn(HTMLInputElement.prototype, 'select');
  expect(moveFieldFocus(screen.getByLabelText('before'), 1)).toBe(true);
  expect(document.activeElement).toHaveAttribute('type', 'password');
  expect(select).toHaveBeenCalledTimes(1);
});

it('hides the keys of the library, and shows what is only named like one', () => {
  const info = normalizeObjectInfo(rawMetadata);
  const marked = (id: string, key: string) => Boolean((info[id].input_types!.required?.[key] ?? info[id].input_types!.optional?.[key])!.password);
  expect(marked('ai_data_extraction', 'api_key')).toBe(true);
  expect(marked('http_request', 'bearer_token')).toBe(true);
  expect(marked('msfragger', 'license_key')).toBe(true);
  expect(marked('s3_download', 'key')).toBe(false);
  expect(marked('csvtk_spread', 'key')).toBe(false);
});

it('says nothing of the default beside a hidden field, in the inspector and in the tooltip', () => {
  render(
    <InspectorParams meta={service} params={{ db_password: KEY }} links={new Map()} kept={[]} onParam={vi.fn()} onShowOnNode={vi.fn()} />,
  );
  const row = document.querySelector('[data-param="db_password"]')!;
  expect(row).not.toHaveTextContent('example');
  expect(row.querySelector('.inspector-param-reset')).toHaveAttribute('title', 'Back to the default');

  const element = document.createElement('div');
  element.className = 'react-flow__node';
  element.dataset.id = 'n';
  element.innerHTML = '<div data-widget="db_password"></div>';
  const g = { id: 'n', meta: service, linkedParams: [] } as unknown as GraphNode;
  const tip = render(<>{describeCanvasTarget(element.firstElementChild as HTMLElement, {
    node: () => ({ id: 'n', position: { x: 0, y: 0 }, data: { g } }), edges: () => [],
  }, i18n.t.bind(i18n))}</>);
  expect(tip.container).toHaveTextContent('Db password');
  expect(tip.container).not.toHaveTextContent('example');
});

it('is no preview in the outline', () => {
  expect(valuePreview(step('a', { pin: '1234', key: 'reads' }), catalogue)).toBe('');
  expect(valuePreview(step('a', { pin: '1234', region: 'eu-west-1' }), catalogue)).toBe('eu-west-1');
});

describe('the bulk edit', () => {
  const edit = (...nodes: WorkflowNode[]) => {
    const onApply = vi.fn();
    render(<BulkParamModal nodes={nodes} objectInfo={catalogue} onApply={onApply} onClose={vi.fn()} />);
    return onApply;
  };

  it('hides the value the steps hold and the one that is typed', () => {
    const onApply = edit(step('a', { api_key: KEY }), step('b', { api_key: KEY }));
    const field = screen.getByLabelText('api_key');
    expect(field).toHaveAttribute('type', 'password');
    expect(field).toHaveAttribute('placeholder', '\u2022'.repeat(8));
    expect(document.body.innerHTML).not.toContain(KEY);

    fireEvent.change(field, { target: { value: 'new key' } });
    fireEvent.click(screen.getByRole('button', { name: 'Show api_key' }));
    expect(field).toHaveAttribute('type', 'text');
    expect(screen.getByLabelText('pin')).toHaveAttribute('type', 'password');
    fireEvent.click(screen.getByRole('button', { name: /^Apply to/ }));
    expect(onApply.mock.calls[0][0][0].values).toEqual(new Map([['a', 'new key'], ['b', 'new key']]));
  });

  it('says that the steps differ, and that none has one', () => {
    edit(step('a', { api_key: KEY }), step('b', { api_key: 'other' }));
    expect(screen.getByLabelText('api_key')).toHaveAttribute('placeholder', '[varies]');
    expect(screen.getByLabelText('pin')).toHaveAttribute('placeholder', 'Use tool default');
  });

  it('judges an input that the catalogue does not list by its name', () => {
    edit(step('a', { token: KEY }, 'unknown'), step('b', { token: KEY }, 'unknown'));
    expect(screen.getByLabelText('token')).toHaveAttribute('type', 'password');
    expect(document.body.innerHTML).not.toContain(KEY);
  });
});

describe('a workflow as text', () => {
  const inner = { nodes: [step('in', { api_key: KEY, key: 'reads' })], edges: [] };
  const workflow = workflowOf(
    step('a', { api_key: KEY, pin: '1234', key: 'results/a.csv', region: 'eu-west-1' }),
    step('b', { api_key: '', db_password: null }),
    step('g', { workflow: inner, input_ports: [] }, 'subgraph'),
    step('u', { auth_token: KEY, inherit_secrets: true, text: 'x' }, 'unknown'),
  );

  it('reads *** for each key, at every depth, and is the same otherwise', () => {
    const before = JSON.stringify(workflow);
    const shown = hideSecrets(workflow, catalogue);
    expect(shown.nodes.map(node => node.params)).toEqual([
      { api_key: '***', pin: '***', key: 'results/a.csv', region: 'eu-west-1' },
      { api_key: '', db_password: null },
      { workflow: { nodes: [step('in', { api_key: '***', key: 'reads' })], edges: [] }, input_ports: [] },
      { auth_token: '***', inherit_secrets: true, text: 'x' },
    ]);
    expect({ ...shown, nodes: [] }).toEqual({ ...workflow, nodes: [] });
    expect(JSON.stringify(workflow)).toBe(before);
  });

  it('hides the keys in the steps the assistant adds together', () => {
    const steps = [{ name: 'ask', type: 'service', params: { api_key: KEY, pin: '1234', region: 'eu-west-1' } }];
    expect(hideSecrets({ steps, links: [] }, catalogue)).toEqual({
      steps: [{ name: 'ask', type: 'service', params: { api_key: '***', pin: '***', region: 'eu-west-1' } }], links: [],
    });
  });

  it('is shown, copied and downloaded without its keys by the export dialog, which says so', async () => {
    const writeText = vi.fn();
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } });
    render(<ExportModal workflow={workflow} objectInfo={catalogue} onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole('tab', { name: 'JSON' }));
    const text = await screen.findByRole<HTMLTextAreaElement>('textbox');
    expect(text.value).not.toContain(KEY);
    expect(JSON.parse(text.value).nodes[0].params.key).toBe('results/a.csv');
    expect(screen.getByText(/Passwords and keys are left out: they read \*\*\* and are asked for again/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Copy to Clipboard' }));
    fireEvent.click(screen.getByRole('button', { name: 'Download .json' }));
    expect(writeText).toHaveBeenCalledExactlyOnceWith(text.value);
    expect(saveToFile).toHaveBeenCalledExactlyOnceWith(text.value, 'W.json', 'application/json');
    vi.unstubAllGlobals();
  });

  it.each<[string, Record<string, unknown>, Record<string, unknown>]>([
    ['headers as JSON text', { headers: `{"Authorization":"Bearer ${KEY}","Accept":"text/csv"}` },
      { headers: '{"Authorization":"***","Accept":"text/csv"}' }],
    ['headers as an object', { headers: { 'X-API-Key': KEY, Accept: 'text/csv' } },
      { headers: { 'X-API-Key': '***', Accept: 'text/csv' } }],
    ['query parameters', { query_params: `{"api_key":"${KEY}","q":"BRCA1"}` },
      { query_params: '{"api_key":"***","q":"BRCA1"}' }],
  ])('hides the only key of a step in its %s, and leaves it out of the export', async (_name, params, shown) => {
    const writeText = vi.fn();
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } });
    const library = normalizeObjectInfo(rawMetadata);
    const request = workflowOf(step('r', { url: 'https://example.org', ...params }, 'http_request'));
    expect(hideSecrets(request, library).nodes[0].params).toEqual({ url: 'https://example.org', ...shown });

    render(<ExportModal workflow={request} objectInfo={library} onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole('tab', { name: 'JSON' }));
    const text = await screen.findByRole<HTMLTextAreaElement>('textbox');
    expect(JSON.parse(text.value).nodes[0].params).toEqual({ url: 'https://example.org', ...shown });

    fireEvent.click(screen.getByRole('button', { name: 'Copy to Clipboard' }));
    fireEvent.click(screen.getByRole('button', { name: 'Download .json' }));
    expect(writeText).toHaveBeenCalledExactlyOnceWith(text.value);
    expect(saveToFile).toHaveBeenLastCalledWith(text.value, 'W.json', 'application/json');
    vi.unstubAllGlobals();
  });

  it('leaves headers without a key as they are typed', () => {
    const request = workflowOf(step('r', { headers: '{ "Accept": "text/csv" }', query_params: 'q=BRCA1' }, 'http_request'));
    expect(hideSecrets(request, normalizeObjectInfo(rawMetadata))).toEqual(request);
  });

  it('is exported as it is without a key', async () => {
    const plain = workflowOf(step('a', { region: 'eu-west-1' }));
    render(<ExportModal workflow={plain} objectInfo={catalogue} onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole('tab', { name: 'JSON' }));
    await waitFor(() => expect(screen.getByRole('textbox')).toHaveValue(JSON.stringify({ ...plain, groups: [] }, null, 2)));
  });
});
