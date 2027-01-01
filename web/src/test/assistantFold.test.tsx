// An answer of the assistant shows what it said. How it came to it stands
// behind one line under the answer, and what the person has to act on or must
// know is never behind it.
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { streamAIChat, type AIChatStep } from '../api/aiChat';
import { cloudInviteSessionAtom } from '../auth/inviteSession';
import AIWorkflowModal from '../components/modals/AIWorkflowModal';
import { setLanguage } from '../i18n';
import { cloudConfigAtom, type CloudConfig } from '../state/appAtoms';
import type { Workflow } from '../types';

vi.mock('../mcp/runtime', () => ({ getMcpRuntime: () => undefined }));
vi.mock('../api/client', () => ({
  ApiError: class ApiError extends Error {},
  apiGet: vi.fn(() => Promise.resolve({ skills: [] })),
  apiPost: vi.fn(() => Promise.resolve({})),
}));
vi.mock('../api/aiChat', () => ({ streamAIChat: vi.fn() }));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));

const WORKFLOW = { id: 'wf-1', version: '2.0', app: 'bionodulo', name: 'Counts', description: '', nodes: [], edges: [], outputs: {} } as Workflow;

const status: AIChatStep = { type: 'status', content: 'Waiting for AI response…', id: 'model-1', status: 'running' };
const thought: AIChatStep = { type: 'thinking', content: 'The user wants a summary.' };
const between: AIChatStep = { type: 'commentary', content: 'I will read the **workflow** first.', id: 'model-1' };
const call = (id: string, name: string, args: Record<string, unknown> = {}): AIChatStep =>
  ({ type: 'tool_call', content: '', name, id, arguments: args, status: 'running' });
const answer = (id: string, name: string, extra: Partial<AIChatStep> = {}): AIChatStep =>
  ({ type: 'tool_result', content: '', name, id, result: { status: 'ok' }, status: 'completed', duration_ms: 300, ...extra });
const reply: AIChatStep = { type: 'reply', content: 'It trims the reads and counts them.' };

let clock = 0;

/** A reply as the engine streams it, held open: `send` adds steps, `finish` ends it. */
function live() {
  let onStep!: (step: AIChatStep) => void;
  let end!: () => void;
  vi.mocked(streamAIChat).mockImplementationOnce((_request, emit, signal) => new Promise<void>((resolve, reject) => {
    onStep = emit;
    end = resolve;
    signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')), { once: true });
  }));
  return {
    send: (...steps: AIChatStep[]) => act(async () => { steps.forEach(onStep); }),
    finish: () => act(async () => { end(); }),
  };
}

const open = () => render(<AIWorkflowModal workflow={WORKFLOW} onClose={() => undefined} onApplyWorkflow={() => undefined} />);

async function ask(text = 'What does it do?') {
  fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), { target: { value: text } });
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Send' })); });
}

/** The chat as it was saved, by this version or an earlier one. */
function saved(...turns: Array<Record<string, unknown>>) {
  localStorage.setItem('bionodulo-ai-sessions', JSON.stringify([{ id: 's1', name: 'Earlier', createdAt: 1, turns }]));
}

const lastAnswer = () => Array.from(document.querySelectorAll<HTMLElement>('.ai-msg.assistant')).at(-1)!;
const line = () => lastAnswer().querySelector<HTMLButtonElement>('.ai-work-toggle')!;
const rows = () => Array.from(lastAnswer().querySelectorAll<HTMLElement>('.ai-step-tool-call'));
const follows = (later: Element, earlier: Element) =>
  Boolean(earlier.compareDocumentPosition(later) & Node.DOCUMENT_POSITION_FOLLOWING);

beforeEach(async () => {
  localStorage.clear();
  Element.prototype.scrollIntoView = vi.fn();
  vi.mocked(streamAIChat).mockReset();
  clock = 1_000_000;
  vi.spyOn(Date, 'now').mockImplementation(() => clock);
  getDefaultStore().set(cloudConfigAtom, { editorMode: false } as CloudConfig);
  getDefaultStore().set(cloudInviteSessionAtom, null);
  await setLanguage('en');
});

afterEach(async () => {
  cleanup();
  vi.restoreAllMocks();
  await setLanguage('en');
});

describe('a finished answer', () => {
  async function threeTools() {
    const stream = live();
    open();
    await ask();
    await stream.send(status, thought, between,
      call('c1', 'get_workflow_summary'), answer('c1', 'get_workflow_summary'),
      call('c2', 'search_literature', { query: 'trimming', params: { api_key: 'sk-live-0123456789' } }),
      answer('c2', 'search_literature', { status: 'error', result: { status: 'error', error: 'Search failed.' } }),
      call('c3', 'get_run_status'), answer('c3', 'get_run_status'));
    clock += 12_000;
    await stream.send(reply);
    await stream.finish();
  }

  it('shows the reply and one closed line: the tools used, how many failed, the time', async () => {
    await threeTools();
    const bubble = lastAnswer();
    expect(bubble).toHaveTextContent('It trims the reads and counts them.');
    expect(line()).toHaveTextContent('Used 3 tools · 1 failed · 12 s');
    expect(line()).toHaveAttribute('aria-expanded', 'false');
    // Nothing else of how it got there is on screen, or in the page at all.
    expect(bubble.textContent).toBe('It trims the reads and counts them.Used 3 tools · 1 failed · 12 s');
    expect(bubble.querySelector('pre')).toBeNull();
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('opens to the reasoning, the text on the way, one row per tool and the status lines, and closes again', async () => {
    await threeTools();
    fireEvent.click(line());
    expect(line()).toHaveAttribute('aria-expanded', 'true');
    const body = document.getElementById(line().getAttribute('aria-controls')!)!;
    expect(within(body).getByText('Reasoning')).toBeInTheDocument();
    expect(within(body).getByText('The user wants a summary.')).toBeInTheDocument();
    expect(within(body).getByText('Assistant update')).toBeInTheDocument();
    expect(within(body).getByText('workflow').tagName).toBe('STRONG');
    expect(within(body).getByText('Model response received')).toBeInTheDocument();
    expect(rows().map(row => row.textContent)).toEqual([
      'Get workflow summaryCompleted0.3 s', 'Search literatureFailed0.3 s', 'Get run statusCompleted0.3 s',
    ]);
    expect(rows()[1]).toHaveClass('failed');
    fireEvent.click(line());
    expect(rows()).toHaveLength(0);
  });

  it('opens a row to what the tool was given and what it answered, without a key', async () => {
    await threeTools();
    fireEvent.click(line());
    const row = within(rows()[1]).getByRole('button');
    expect(row).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(row);
    const [given, answered] = Array.from(rows()[1].querySelectorAll('pre'), pre => pre.textContent);
    expect(given).toContain('"query": "trimming"');
    expect(given).toContain('"api_key": "***"');
    expect(answered).toContain('Search failed.');
    expect(document.body.innerHTML).not.toContain('sk-live-0123456789');
    expect(rows()[0].querySelector('pre')).toBeNull();
  });

  it('says "Details" where no tool was used, and no line where there is nothing to show', async () => {
    const stream = live();
    open();
    await ask();
    clock += 3_000;
    await stream.send(status, reply);
    await stream.finish();
    expect(line()).toHaveTextContent(/^Details · 3 s$/);

    const bare = live();
    await ask('And again?');
    await bare.send(reply);
    await bare.finish();
    expect(lastAnswer().querySelector('.ai-work')).toBeNull();
  });

  it('is closed in a chat saved earlier, which says no time, and shows the model once opened', () => {
    saved({ id: 't1', role: 'user', content: 'Summarise' }, { id: 't2', role: 'assistant', model: 'test-model', steps: [
      { type: 'status', content: 'Waiting for AI response…', id: 'm', status: 'running' }, thought,
      { type: 'tool_result', content: '', name: 'scan', result: { ok: true } }, reply,
    ] });
    open();
    expect(line()).toHaveTextContent(/^Used 1 tool$/);
    expect(line()).toHaveAttribute('aria-expanded', 'false');
    expect(lastAnswer().textContent).toBe('It trims the reads and counts them.Used 1 tool');
    fireEvent.click(line());
    expect(rows().map(row => row.textContent)).toEqual(['ScanCompleted']);
    expect(screen.getByText('test-model')).toBeInTheDocument();
  });

  it('is in Spanish', async () => {
    await setLanguage('es');
    saved({ id: 't2', role: 'assistant', startedAt: 1_000, lastActivityAt: 6_000, steps: [
      call('a', 'scan'), answer('a', 'scan', { status: 'error' }), call('b', 'scan'), answer('b', 'scan', { status: 'error' }), reply,
    ] });
    open();
    expect(line()).toHaveTextContent('Usó 2 herramientas · 2 fallidas · 5 s');
  });
});

describe('while the assistant works', () => {
  it('shows one live line: what it is doing, the seconds, Stop', async () => {
    const stream = live();
    open();
    await ask();
    const doing = () => within(lastAnswer()).getByRole('status').textContent;
    expect(doing()).toBe('Request queued');
    await stream.send(status);
    expect(doing()).toBe('Thinking');
    await stream.send(call('c1', 'get_workflow_summary'));
    expect(doing()).toBe('Get workflow summary');
    await stream.send(answer('c1', 'get_workflow_summary'), call('c2', 'search_literature'));
    // One line, not a growing list.
    expect(doing()).toBe('Search literature');
    expect(lastAnswer().querySelectorAll('li')).toHaveLength(0);
    expect(lastAnswer().querySelectorAll('.ai-work-line')).toHaveLength(1);
    expect(within(lastAnswer()).getByRole('button', { name: 'Stop' })).toHaveAttribute('title', 'Stop generating');
    expect(lastAnswer().querySelector('.ai-spinner')).not.toBeNull();
  });

  it('does not name a tool that has answered, and says that the answer is being written once the reply begins', async () => {
    const stream = live();
    open();
    await ask();
    const doing = () => within(lastAnswer()).getByRole('status').textContent;
    await stream.send(status, call('c1', 'check_environment'));
    expect(doing()).toBe('Check environment');
    await stream.send(answer('c1', 'check_environment'));
    expect(doing()).toBe('Thinking');
    await stream.send({ ...status, id: 'model-2' }, { type: 'reply_delta', content: '\n\n', id: 'model-2' });
    expect(doing()).toBe('Thinking');
    await stream.send({ type: 'reply_delta', content: 'It trims', id: 'model-2' });
    expect(doing()).toBe('Writing the answer');
    await stream.send({ ...reply, id: 'model-2' });
    expect(doing()).toBe('Writing the answer');
  });

  it('says what it is doing in Spanish', async () => {
    await setLanguage('es');
    const stream = live();
    open();
    const field = document.querySelector('.ai-input-row input[type="text"]')!;
    fireEvent.change(field, { target: { value: 'Hola' } });
    await act(async () => { fireEvent.keyDown(field, { key: 'Enter' }); });
    await stream.send(status);
    expect(within(lastAnswer()).getByRole('status').textContent).toBe('Pensando');
    await stream.send({ type: 'reply_delta', content: 'Recorta', id: 'model-1' });
    expect(within(lastAnswer()).getByRole('status').textContent).toBe('Escribiendo la respuesta');
  });

  it('keeps what it last said on the way in sight until newer text comes, and folds it then', async () => {
    const stream = live();
    open();
    await ask();
    const said = () => Array.from(lastAnswer().querySelectorAll('.ai-step-reply'), el => el.textContent!.trim());
    const doing = () => within(lastAnswer()).getByRole('status').textContent;
    await stream.send(status, { type: 'reply_delta', content: 'First I list the steps.', id: 'model-1' });
    const shown = lastAnswer().querySelector('.ai-step-reply');
    await stream.send({ type: 'commentary', content: 'First I list the steps.', id: 'model-1' });
    // The sentence stays where it was, and the line does not say it a second time.
    expect(said()).toEqual(['First I list the steps.']);
    expect(lastAnswer().querySelector('.ai-step-reply')).toBe(shown);
    expect(doing()).toBe('Thinking');
    await stream.send(call('c1', 'scan'));
    fireEvent.click(line());
    expect(said()).toEqual(['First I list the steps.']);
    expect(screen.getAllByText('First I list the steps.')).toHaveLength(1);
    expect(doing()).toBe('Scan');
    // The next round's text takes its place, and the earlier one is folded.
    await stream.send(answer('c1', 'scan'), { ...status, id: 'model-2' }, { type: 'reply_delta', content: 'Now I read the log.', id: 'model-2' });
    expect(said()).toEqual(['Now I read the log.']);
    expect(screen.getAllByText('First I list the steps.')).toHaveLength(1);
    await stream.send({ type: 'commentary', content: 'Now I read the log.', id: 'model-2' }, call('c2', 'read_log'), answer('c2', 'read_log'));
    expect(said()).toEqual(['Now I read the log.']);
    await stream.send(reply);
    await stream.finish();
    expect(said()).toEqual(['It trims the reads and counts them.']);
  });

  it('counts the seconds outside what a screen reader is told', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
    try {
      const stream = live();
      open();
      await ask();
      await stream.send(call('c1', 'scan'));
      clock += 7_000;
      act(() => { vi.advanceTimersByTime(1_000); });
      expect(within(lastAnswer()).getByText('7 s')).toBeInTheDocument();
      expect(screen.getByRole('status').textContent).toBe('Scan');
    } finally {
      vi.useRealTimers();
    }
  });

  it('opens while it works, fills as it goes, and stays open and focused when the answer is there', async () => {
    const stream = live();
    open();
    await ask();
    await stream.send(status, call('c1', 'get_workflow_summary'));
    const toggle = within(lastAnswer()).getByRole('button', { name: 'Details' });
    act(() => toggle.focus());
    fireEvent.click(toggle);
    expect(rows().map(row => row.textContent)).toEqual(['Get workflow summaryRunning']);
    await stream.send(answer('c1', 'get_workflow_summary'), call('c2', 'scan'));
    expect(rows().map(row => row.textContent)).toEqual(['Get workflow summaryCompleted0.3 s', 'ScanRunning']);
    await stream.send(answer('c2', 'scan'), { type: 'reply_delta', content: 'It trims', id: 'model-2' });
    // The reply streams above the line.
    const streamed = within(lastAnswer()).getByText('It trims');
    expect(follows(line(), streamed)).toBe(true);
    await stream.send(reply);
    await stream.finish();
    expect(line()).toBe(toggle);
    expect(toggle).toHaveFocus();
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(toggle).toHaveTextContent(/^Used 2 tools · 1 s$/);
    expect(rows()).toHaveLength(2);
  });

  it('opens by a click on what it says it is doing', async () => {
    const stream = live();
    open();
    await ask();
    await stream.send(call('c1', 'scan'));
    fireEvent.click(screen.getByRole('status'));
    expect(rows()).toHaveLength(1);
  });
});

describe('what is never folded', () => {
  it('a proposal: after the reply, before the line, with the tools beside it folded', async () => {
    const stream = live();
    open();
    await ask('Add a QC step');
    await stream.send(call('c1', 'add_node'), answer('c1', 'add_node'),
      { type: 'propose_changes', content: '', description: 'Adds FastQC.', workflow: { nodes: [], edges: [] } }, reply);
    await stream.finish();
    const bubble = lastAnswer();
    const said = within(bubble).getByText('It trims the reads and counts them.');
    const apply = within(bubble).getByRole('button', { name: 'Apply Changes' });
    expect(within(bubble).getByText('Adds FastQC.')).toBeInTheDocument();
    expect(follows(apply, said)).toBe(true);
    expect(follows(line(), apply)).toBe(true);
    expect(rows()).toHaveLength(0);
    expect(line()).toHaveTextContent('Used 1 tool');
  });

  it('a stopped answer keeps what it last said on the way and that it was stopped', async () => {
    const stream = live();
    open();
    await ask();
    await stream.send(status, { type: 'commentary', content: 'First I list the steps.', id: 'a' }, call('c1', 'scan'),
      answer('c1', 'scan'), { type: 'commentary', content: 'Now I read the log.', id: 'b' }, call('c2', 'read_log'));
    clock += 4_000;
    await act(async () => { fireEvent.click(within(lastAnswer()).getByRole('button', { name: 'Stop' })); });

    const bubble = lastAnswer();
    expect(bubble.textContent).toBe('Now I read the log. Stopped by user.Used 2 tools · 4 s');
    expect(bubble).not.toHaveClass('ai-error');
    fireEvent.click(line());
    // What it had in sight is not there a second time, and the unanswered tool does not run on.
    expect(screen.getAllByText('Now I read the log.')).toHaveLength(1);
    expect(screen.getByText('First I list the steps.')).toBeInTheDocument();
    expect(rows().map(row => row.textContent)).toEqual(['ScanCompleted0.3 s', 'Read logNo answer']);
  });

  // A model may write only line breaks before it calls a tool. The engine sends
  // them live, but no commentary for them: they are not something it said.
  const blank: AIChatStep = { type: 'reply_delta', content: '\n\n', id: 'model-2' };
  const beforeTheCut: AIChatStep[] = [
    status, { type: 'commentary', content: 'The index is missing.', id: 'model-1' }, call('c1', 'scan'), answer('c1', 'scan'),
    blank, call('c2', 'read_log'), answer('c2', 'read_log'),
  ];

  it('a stopped answer keeps its last text when the model wrote only line breaks after it', async () => {
    const stream = live();
    open();
    await ask();
    await stream.send(...beforeTheCut);
    await act(async () => { fireEvent.click(within(lastAnswer()).getByRole('button', { name: 'Stop' })); });
    expect(lastAnswer().textContent).toBe('The index is missing. Stopped by user.Used 2 tools · 1 s');
    expect(lastAnswer().querySelectorAll('.ai-step-reply')).toHaveLength(1);
  });

  it('a failed answer keeps its last text when the model wrote only line breaks after it', async () => {
    vi.mocked(streamAIChat).mockImplementationOnce(async (_request, onStep) => {
      beforeTheCut.forEach(onStep);
      throw new Error('offline');
    });
    open();
    await ask();
    expect(within(lastAnswer()).getByText('The index is missing.')).toBeInTheDocument();
    expect(lastAnswer().querySelectorAll('.ai-step-reply')).toHaveLength(1);
  });

  it('a saved answer with an empty reply keeps its last text', () => {
    saved({ id: 't2', role: 'assistant', steps: [between, call('c1', 'scan'), { type: 'reply', content: '  \n' }] });
    open();
    expect(lastAnswer().textContent).toBe('I will read the workflow first.Used 1 tool');
  });

  it('a failed request says why', async () => {
    vi.mocked(streamAIChat).mockImplementationOnce(async (_request, onStep) => {
      onStep(call('c1', 'scan'));
      onStep({ type: 'commentary', content: 'Looking at the run.', id: 'a' });
      throw new Error('offline');
    });
    open();
    await ask();
    const bubble = lastAnswer();
    expect(within(bubble).getByRole('alert')).toHaveTextContent('The assistant request failed: offline');
    expect(within(bubble).getByText('Looking at the run.')).toBeInTheDocument();
    expect(line()).toHaveAttribute('aria-expanded', 'false');
  });

  it('that an answer was interrupted, and that attachments were not sent again', () => {
    saved({ id: 't1', role: 'user', content: 'Summarise' }, { id: 't2', role: 'assistant', streaming: true, steps: [
      { type: 'status', content: 'Attachments from before the reload were not sent again: reads.csv. Attach them again to include them.', status: 'completed' },
      call('c1', 'scan'),
    ] });
    open();
    const bubble = lastAnswer();
    expect(bubble).toHaveTextContent('Attachments from before the reload were not sent again: reads.csv.');
    expect(bubble).toHaveTextContent('Interrupted when the assistant closed.');
    expect(line()).toHaveTextContent(/^Used 1 tool$/);
  });

  it('a stopped answer in a chat saved by an earlier version', () => {
    saved({ id: 't2', role: 'assistant', steps: [
      between, call('c1', 'scan'), { type: 'status', content: 'Stopped by user.' },
    ] });
    open();
    expect(lastAnswer().textContent).toBe('I will read the workflow first. Stopped by user.Used 1 tool');
  });
});
