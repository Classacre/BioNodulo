import { fireEvent, render, screen } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setLanguage } from '../../i18n';
import { activeModalAtom } from '../modals/modalRegistry';
import { ChatWorkNote } from './ChatWorkNote';

const mocks = vi.hoisted(() => ({ read: vi.fn(), kept: vi.fn() }));
vi.mock('./auditStores', () => ({ auditOf: () => ({ read: mocks.read }) }));
vi.mock('../workflow/whereKept', () => ({ whereKept: mocks.kept }));

const entry = (app: string | null, at = '2026-12-31T06:49:00Z') => ({
  id: at, at, action: 'update', person: 'Ada', mine: true, app, assistant: true, changes: null, runId: null, notes: [],
});

beforeEach(async () => {
  await setLanguage('en');
  mocks.kept.mockReset().mockReturnValue('cloud');
  mocks.read.mockReset().mockResolvedValue({ entries: [], next: null });
});
afterEach(() => { getDefaultStore().set(activeModalAtom, null); });

describe('the note in the assistant window', () => {
  it('names the AI app that worked on the workflow last, and opens what it did', async () => {
    mocks.read.mockResolvedValue({ entries: [entry(null, '2026-12-31T08:00:00Z'), entry('ChatGPT'), entry('Claude', '2026-12-30T00:00:00Z')], next: null });
    render(<ChatWorkNote workflowId="wf" />);
    expect(await screen.findByText(/^ChatGPT worked on this workflow, last on Dec 31, 2026/)).toBeInTheDocument();
    expect(mocks.read).toHaveBeenCalledExactlyOnceWith({ assistant: true });
    fireEvent.click(screen.getByRole('button', { name: 'See what it did' }));
    expect(getDefaultStore().get(activeModalAtom)).toMatchObject({ id: 'audit', args: { assistantOnly: true } });
  });

  it('calls an app whose name is not known an AI app in the person\'s language', async () => {
    await setLanguage('es');
    mocks.read.mockResolvedValue({ entries: [entry('AI app')], next: null });
    render(<ChatWorkNote workflowId="wf" />);
    expect(await screen.findByText(/^Aplicación de IA trabajó en este flujo de trabajo/)).toBeInTheDocument();
  });

  it('is not there when only the editor\'s own assistant did something, when the log cannot be read, or off the cloud', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    mocks.read.mockResolvedValueOnce({ entries: [entry(null)], next: null }).mockRejectedValueOnce(new Error('offline'));
    const view = render(<ChatWorkNote workflowId="wf" />);
    await vi.waitFor(() => expect(mocks.read).toHaveBeenCalledOnce());
    view.rerender(<ChatWorkNote workflowId="other" />);
    await vi.waitFor(() => expect(mocks.read).toHaveBeenCalledTimes(2));
    mocks.kept.mockReturnValue('here');
    view.rerender(<ChatWorkNote workflowId="local" />);
    expect(mocks.read).toHaveBeenCalledTimes(2);
    expect(view.container).toBeEmptyDOMElement();
  });
});
