// The question before a run in the cloud tells a password that goes along from
// a key that is only named: the keys stored on this computer stay here.
import { isValidElement, type ReactElement } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { askBeforeCloudRun } from '../features/runs/cloudRunQuestion';
import { setLanguage } from '../i18n';
import type { ObjectInfo, Workflow } from '../types';

const mocks = vi.hoisted(() => ({ confirmDialog: vi.fn(async (_options: { message: unknown }) => true) }));
vi.mock('../state/dialogs', async importOriginal => ({ ...await importOriginal<typeof import('../state/dialogs')>(), ...mocks }));
vi.mock('../features/cloudRuns/computeRates', async () => {
  const { OFFLINE_RATES } = await import('../utils/computeSpec');
  return { loadComputeRates: vi.fn(async () => OFFLINE_RATES) };
});

const step = (id: string, params: Record<string, unknown>) => ({ id, type: 's3_download', position: [0, 0], params, ui: { title: id } });
const flow = (nodes: unknown[], parameters: unknown[] = []) => (
  { id: 'wf', version: '2.0', app: 'bionodulo', name: 'Keys', description: '', nodes, edges: [], outputs: {}, parameters } as unknown as Workflow);

/** The sentences of the question, or null when nothing was asked. */
async function asked(workflow: Workflow): Promise<string[] | null> {
  await askBeforeCloudRun(workflow, {}, {} as ObjectInfo, []);
  const message = mocks.confirmDialog.mock.calls[0]?.[0].message;
  if (!isValidElement(message)) return null;
  const { children } = (message as ReactElement<{ children: ReactElement<{ children: string }>[] }>).props;
  return children.map(line => line.props.children);
}

beforeEach(async () => {
  await setLanguage('en');
  mocks.confirmDialog.mockClear();
});

describe('the question before a cloud run', () => {
  it('says that a stored key is not there, and not that it is sent', async () => {
    const text = (await asked(flow([step('Fetch', { secret_key: 'credential://lab' })])))!.join(' ');
    expect(text).toContain('Fetch: Secret key names a key that is stored on this computer. The cloud does not have it');
    expect(text).not.toContain('password');
  });

  it('names a typed password and a stored key each in its own sentence', async () => {
    const text = (await asked(flow([step('Fetch', { secret_key: 'typed-by-hand' }), step('Store', { secret_key: 'credential://lab' })])))!;
    expect(text.at(-2)).toBe('It holds a password (Fetch: Secret key), which is sent with it.');
    expect(text.at(-1)).toMatch(/^Store: Secret key names a key/);
  });

  it('follows a field to the workflow parameter that names the key', async () => {
    const text = (await asked(flow([step('Fetch', { secret_key: '{{lab_password}}' })], [{ name: 'lab_password', value: 'credential://lab' }])))!.join(' ');
    expect(text).toContain('names a key that is stored on this computer');
    expect(text).not.toContain('It holds a password');
  });

  it('is not asked without either', async () => {
    expect(await asked(flow([step('Fetch', { bucket: 'open-data' })]))).toBeNull();
  });
});
