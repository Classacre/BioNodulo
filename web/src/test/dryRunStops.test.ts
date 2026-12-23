import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { getDefaultStore } from 'jotai';
import { runFeedback, type RunFeedbackHost } from '../features/runFeedback/runFeedback';
import { dryRunStops, reportDryRunStops } from '../features/runs/dryRunStops';
import { setLanguage } from '../i18n';
import { flushLogs, logsAtom, setLogs } from '../state/logs';

const REFUSED = 'The run stops this step if it starts a tool.';
const step = (node_id: string, fields: Record<string, unknown> = {}) => ({
  node_id, display_name: '', cache: { hit: false }, environment_missing: REFUSED, ...fields,
});

// What the canvas calls the open workflow's nodes.
const titles: Record<string, string> = { sort: 'My sort', index: 'BWA Index', sg: 'Variant calling' };
const host: RunFeedbackHost = {
  nodeTitle: nodeId => titles[nodeId], showNode: () => {}, showResults: () => {}, showConsole: () => {},
};

beforeEach(async () => {
  await setLanguage('en');
  runFeedback.setHost(host);
});

afterEach(async () => {
  runFeedback.setHost(null);
  setLogs([]);
  await setLanguage('en');
});

describe('the steps a run would stop at', () => {
  it('are those the run would execute and the engine has a reason for', () => {
    const stops = dryRunStops([
      step('sort'),
      step('replayed', { cache: { hit: true } }),
      step('muted', { status: 'muted' }),
      step('ready', { environment_missing: undefined }),
      step('empty', { environment_missing: '' }),
      step('odd', { environment_missing: 3 }),
      null,
      'text',
    ]);

    expect(stops).toEqual({
      message: 'The tools of this workflow are not installed and Environment isolation is set to Always. '
        + 'The run stops at this step if it starts a tool: My sort',
      all: 'The tools of this workflow are not installed and Environment isolation is set to Always. '
        + 'The run stops at this step if it starts a tool: My sort',
      reasons: { sort: REFUSED },
    });
  });

  it('are none when every step would run', () => {
    expect(dryRunStops([step('sort', { environment_missing: undefined })])).toBeNull();
    expect(dryRunStops([])).toBeNull();
    expect(dryRunStops(undefined)).toBeNull();
    expect(dryRunStops({ sort: step('sort') })).toBeNull();
  });

  it('are counted when there are several, and the message names three of them', () => {
    const three = dryRunStops([step('sort'), step('index'), step('call', { display_name: 'BCFtools Call' })]);
    expect(three?.message).toMatch(/stops at these 3 steps if they start a tool: My sort, BWA Index, BCFtools Call$/);
    expect(three?.all).toBe(three?.message);

    const five = dryRunStops(['sort', 'index', 'a', 'b', 'c'].map(id => step(id)));
    expect(five?.message).toMatch(/these 5 steps if they start a tool: My sort, BWA Index, a, \+2 more$/);
    expect(five?.all).toMatch(/these 5 steps if they start a tool: My sort, BWA Index, a, b, c$/);
  });

  it('are named as the canvas names them, and inside a subgraph behind its title', () => {
    const named = (entry: unknown) => dryRunStops([entry])?.message.split('starts a tool: ')[1];

    expect(named(step('sort', { display_name: 'SAMtools Sort' }))).toBe('My sort');
    expect(named(step('gone', { display_name: 'SAMtools Sort' }))).toBe('SAMtools Sort');
    expect(named(step('gone'))).toBe('gone');
    expect(named(step('sg/sort', { subgraph_path: 'sg', display_name: 'SAMtools Sort' }))).toBe('Variant calling / SAMtools Sort');
    // The canvas title of a top-level step says nothing about an inner step of the same id.
    expect(named(step('sg/sort', { subgraph_path: 'sg' }))).toBe('Variant calling / sort');
    expect(named(step('sg/deeper/sv', { subgraph_path: 'sg' }))).toBe('Variant calling / sv');
    expect(named(step('other/sv', { subgraph_path: 'other', display_name: 'Manta' }))).toBe('other / Manta');
  });

  it('are told in Spanish', async () => {
    await setLanguage('es');

    expect(dryRunStops([step('sort')])?.message).toBe(
      'Las herramientas de este flujo de trabajo no están instaladas y Aislamiento de entorno está en Siempre. '
      + 'La ejecución se detiene en este paso si inicia una herramienta: My sort',
    );
    const many = dryRunStops(['sort', 'index', 'a', 'b'].map(id => step(id)));
    expect(many?.message).toMatch(/se detiene en estos 4 pasos si inician una herramienta: My sort, BWA Index, a, \+1 más$/);
  });

  it('go to the console with the engine\'s reason for each', () => {
    const nodes = ['sort', 'index', 'a', 'b'].map(id => step(id));

    expect(reportDryRunStops('plan', nodes)).toBe(dryRunStops(nodes)?.message);

    flushLogs();
    const lines = getDefaultStore().get(logsAtom);
    expect(lines).toHaveLength(1);
    expect(lines[0]).toMatchObject({ run_id: 'plan', node_id: 'engine', level: 'warn', message: dryRunStops(nodes)?.all });
    expect(JSON.parse(lines[0].detail ?? '')).toEqual({ sort: REFUSED, index: REFUSED, a: REFUSED, b: REFUSED });

    expect(reportDryRunStops('plan', [])).toBeUndefined();
    flushLogs();
    expect(getDefaultStore().get(logsAtom)).toHaveLength(1);
  });
});
