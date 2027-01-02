import { act, fireEvent, render, screen } from '@testing-library/react';
import { Provider, createStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api/client';
import { streamAIChat, type AIChatStep } from '../api/aiChat';
import { cloudConfigAtom, type CloudConfig } from '../state/appAtoms';
import { toast } from '../state/notifications';
import type { Workflow } from '../types';
// Compiled here, once: that belongs to no case's time (as in AIWorkflowModal.test.tsx).
import '../components/modals/AIWorkflowModal';

vi.mock('../mcp/runtime', () => ({ getMcpRuntime: () => undefined }));
vi.mock('../api/client', () => {
  class ApiError extends Error {
    constructor(message: string, public status: number, _statusText: string, public body: unknown) {
      super(message);
    }
  }
  return { ApiError, apiGet: vi.fn(() => Promise.resolve({ skills: [] })) };
});
vi.mock('../api/aiChat', () => ({ streamAIChat: vi.fn() }));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));

const KEY = 'bionodulo-ai-sessions';
const PLACEHOLDER = 'Ask about workflows...';

const workflow: Workflow = {
  id: 'wf-1', version: '2.0', app: 'bionodulo', name: 'Chat workflow', description: '',
  nodes: [], edges: [], outputs: {},
};

type StreamHandle = { emit: (step: AIChatStep) => void; finish: () => void; request: Record<string, unknown> };

/** The next streamAIChat call stays open until the test finishes it. */
function holdNextStream(): Promise<StreamHandle> {
  return new Promise(resolveHandle => {
    vi.mocked(streamAIChat).mockImplementationOnce((request, onStep) => new Promise<void>(finish => {
      resolveHandle({ emit: onStep, finish: () => finish(), request: request as Record<string, unknown> });
    }));
  });
}

function writesTo(spy: ReturnType<typeof vi.spyOn>, key = KEY): string[] {
  return spy.mock.calls.filter(call => call[0] === key).map(call => String(call[1]));
}

function savedSessions(): Array<{ id: string; name: string; turns: Array<Record<string, unknown>> }> {
  return JSON.parse(localStorage.getItem(KEY) || '[]');
}

async function renderModal() {
  const { setLanguage } = await import('../i18n');
  await setLanguage('en');
  const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
  const store = createStore();
  store.set(cloudConfigAtom, { editorMode: false } as CloudConfig);
  return render(
    <Provider store={store}>
      <AIWorkflowModal workflow={workflow} onClose={() => undefined} onApplyWorkflow={() => undefined} />
    </Provider>,
  );
}

async function attach(view: ReturnType<typeof render>, files: File[]) {
  await act(async () => {
    fireEvent.change(view.container.querySelector('input[type="file"]')!, { target: { files } });
    for (let i = 0; i < 20; i += 1) await Promise.resolve();
  });
}

async function readerTick() {
  // FileReader in jsdom completes on a real timer.
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 20)); });
}

beforeEach(() => {
  localStorage.clear();
  vi.mocked(streamAIChat).mockReset();
  Element.prototype.scrollIntoView = vi.fn();
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('AI chat persistence', () => {
  it('writes at most once per 500 ms while a reply streams, and still writes mid-stream', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] });
    const view = await renderModal();
    // The first write (the session created on open) is not part of the stream.
    await act(async () => { await vi.advanceTimersByTimeAsync(600); });
    const setItem = vi.spyOn(Storage.prototype, 'setItem');
    const stream = holdNextStream();
    fireEvent.change(screen.getByPlaceholderText(PLACEHOLDER), { target: { value: 'Explain this workflow' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Send' })); });
    const { emit, finish } = await stream;

    // 100 tokens over 2 seconds.
    for (let i = 0; i < 100; i += 1) {
      act(() => emit({ type: 'reply_delta', content: `token${i} ` }));
      await act(async () => { await vi.advanceTimersByTimeAsync(20); });
    }
    const midStream = writesTo(setItem);
    expect(midStream.length).toBeGreaterThanOrEqual(3);
    expect(midStream.length).toBeLessThanOrEqual(5);
    // A turn saved mid-stream is what a reload marks as interrupted.
    expect(JSON.parse(midStream[midStream.length - 1])[0].turns.at(-1).streaming).toBe(true);

    await act(async () => { emit({ type: 'reply', content: 'Done.' }); finish(); });
    await act(async () => { await vi.advanceTimersByTimeAsync(600); });
    const final = savedSessions()[0].turns.at(-1)!;
    expect(final.streaming).toBe(false);
    expect(JSON.stringify(final)).toContain('Done.');
    view.unmount();
  });

  it('never stores attachment bytes, and a reload keeps the file names', async () => {
    const view = await renderModal();
    const stream = holdNextStream();
    await attach(view, [new File(['sample,count\nA,1'], 'counts.csv', { type: 'text/csv' })]);
    await readerTick();
    expect(screen.getByText('counts.csv')).toBeInTheDocument();
    fireEvent.change(screen.getByPlaceholderText(PLACEHOLDER), { target: { value: 'Summarise the file' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Send' })); });
    const { request, emit, finish } = await stream;
    expect((request.files as Array<{ content: string }>)[0].content).toMatch(/^data:/);
    await act(async () => { emit({ type: 'reply', content: 'Summary.' }); finish(); });
    view.unmount();

    const raw = localStorage.getItem(KEY)!;
    expect(raw).not.toContain('data:');
    expect(raw).not.toContain('base64');
    const userTurn = savedSessions()[0].turns.find(turn => turn.role === 'user')!;
    expect(userTurn.files).toEqual([{ name: 'counts.csv', mime_type: 'text/csv' }]);
  });

  it('regenerates after a reload without the dropped attachment bytes and says so', async () => {
    localStorage.setItem(KEY, JSON.stringify([{ id: 's1', name: 'Chat', createdAt: 1, turns: [
      { role: 'user', content: 'Summarise the file', files: [{ name: 'counts.csv', mime_type: 'text/csv' }] },
      { role: 'assistant', content: 'Summary.' },
    ] }]));
    const view = await renderModal();
    const stream = holdNextStream();
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Regenerate/ })); });
    const { request, finish } = await stream;
    expect(request.files).toEqual([]);
    expect(request.message).toBe('Summarise the file');
    expect(screen.getByText(/Attachments from before the reload were not sent again: counts\.csv/)).toBeInTheDocument();
    await act(async () => { finish(); });
    view.unmount();
  });

  it('bounds what it stores: newest 30 sessions, oversized proposals and tool payloads in summary', async () => {
    const bigWorkflow = { ...workflow, nodes: Array.from({ length: 400 }, (_, i) => ({ id: `n${i}`, type: 'fastqc', position: { x: i, y: i }, params: { note: 'x'.repeat(40) } })) };
    const sessions = Array.from({ length: 35 }, (_, i) => ({ id: `s${i}`, name: `Session ${i}`, createdAt: i, turns: [
      { id: `t${i}`, role: 'assistant', steps: [
        { type: 'propose_changes', content: '', description: 'Add QC', workflow: bigWorkflow },
        { type: 'tool_result', content: '', name: 'search', status: 'completed', result: { status: 'ok', result: { status: 'cancelled', rows: 'y'.repeat(30_000) } } },
      ] },
    ] }));
    localStorage.setItem(KEY, JSON.stringify(sessions));
    const view = await renderModal();
    view.unmount();

    const saved = savedSessions();
    expect(saved).toHaveLength(30);
    expect(saved[0].id).toBe('s0');
    const [proposal, toolResult] = saved[0].turns[0].steps as Array<Record<string, unknown>>;
    expect(proposal).toMatchObject({ type: 'propose_changes', description: 'Add QC' });
    expect(proposal.workflow).toBeUndefined();
    expect(toolResult.result).toEqual({ status: 'ok', result: { status: 'cancelled' } });
    expect(localStorage.getItem(KEY)!.length).toBeLessThan(50_000);
  });

  it('keeps the sessions in use when it has to leave one out, and says which', async () => {
    const info = vi.spyOn(toast, 'info');
    // Thirty saved sessions, newest first: Session 29 is the oldest.
    const sessions = Array.from({ length: 30 }, (_, i) => ({ id: `s${i}`, name: `Session ${i}`, createdAt: 1_000 - i,
      turns: [{ id: `t${i}`, role: 'assistant', content: `Hello ${i}` }] }));
    localStorage.setItem(KEY, JSON.stringify(sessions));
    const view = await renderModal();
    const openSession = (name: string) => {
      fireEvent.click(screen.getByTitle('Sessions'));
      fireEvent.click(screen.getByText(name));
    };

    openSession('Session 29');
    const stream = holdNextStream();
    fireEvent.change(screen.getByPlaceholderText(PLACEHOLDER), { target: { value: 'Still using this one' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Send' })); });
    const { emit, finish } = await stream;
    await act(async () => { emit({ type: 'reply', content: 'Yes.' }); finish(); });
    fireEvent.click(screen.getByTitle('Sessions'));
    fireEvent.click(screen.getByRole('button', { name: 'New' }));
    openSession('Session 29');
    view.unmount();

    const saved = savedSessions();
    expect(saved).toHaveLength(30);
    const kept = saved.find(session => session.id === 's29');
    expect(kept?.turns.some(turn => turn.content === 'Still using this one')).toBe(true);
    // The least recently used session is the one left out, and the user is told.
    expect(saved.map(session => session.id)).not.toContain('s28');
    expect(info).toHaveBeenCalledWith('Older chats are not saved', {
      message: expect.stringContaining('"Session 28" will be gone when you close the chat or reload, unless you open it again first.'),
    });
  });

  it('writes pending changes when the page is hidden', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] });
    const view = await renderModal();
    await act(async () => { await vi.advanceTimersByTimeAsync(600); });
    const setItem = vi.spyOn(Storage.prototype, 'setItem');
    fireEvent.click(screen.getByTitle('Sessions'));
    act(() => { fireEvent.click(screen.getByRole('button', { name: 'New' })); });
    expect(writesTo(setItem)).toHaveLength(0);
    act(() => { window.dispatchEvent(new Event('pagehide')); });
    expect(writesTo(setItem)).toHaveLength(1);
    expect(savedSessions()).toHaveLength(2);
    view.unmount();
  });

  it('reports a storage quota failure once instead of failing silently', async () => {
    const warning = vi.spyOn(toast, 'warning');
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('The quota has been exceeded.', 'QuotaExceededError');
    });
    const view = await renderModal();
    for (let i = 0; i < 3; i += 1) {
      fireEvent.click(screen.getByTitle('Sessions'));
      act(() => { fireEvent.click(screen.getByRole('button', { name: 'New' })); });
      act(() => { window.dispatchEvent(new Event('pagehide')); });
    }
    expect(warning).toHaveBeenCalledTimes(1);
    expect(warning).toHaveBeenCalledWith('Chat history is not being saved', expect.objectContaining({ message: expect.any(String) }));
    view.unmount();
  });
});

describe('AI chat input limits', () => {
  it('keeps at most five attachments on a message', async () => {
    const warning = vi.spyOn(toast, 'warning');
    const view = await renderModal();
    await attach(view, Array.from({ length: 6 }, (_, i) => new File([`f${i}`], `file${i}.txt`, { type: 'text/plain' })));
    await readerTick();
    expect(screen.getByText('file4.txt')).toBeInTheDocument();
    expect(screen.queryByText('file5.txt')).not.toBeInTheDocument();
    expect(warning).toHaveBeenCalledWith('Attach at most 5 files to one message.');
    view.unmount();
  });

  it('does not send a message over the backend limit', async () => {
    const error = vi.spyOn(toast, 'error');
    const view = await renderModal();
    const input = screen.getByPlaceholderText(PLACEHOLDER);
    fireEvent.change(input, { target: { value: 'a'.repeat(200_001) } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Send' })); });
    expect(streamAIChat).not.toHaveBeenCalled();
    expect(error).toHaveBeenCalledWith(expect.stringContaining('too long'));
    expect((input as HTMLInputElement).value).toHaveLength(200_001);
    view.unmount();
  });

  it('shows the validation detail when the backend still refuses a message', async () => {
    vi.mocked(streamAIChat).mockRejectedValueOnce(new ApiError('HTTP 422', 422, 'Unprocessable Entity', {
      detail: [{ loc: ['body', 'files'], msg: 'List should have at most 5 items after validation, not 6', type: 'too_long' }],
    }));
    const view = await renderModal();
    fireEvent.change(screen.getByPlaceholderText(PLACEHOLDER), { target: { value: 'help' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Send' })); });
    expect(await screen.findByText(/List should have at most 5 items after validation, not 6/)).toBeInTheDocument();
    view.unmount();
  });

  it('does not send while an input method is composing', async () => {
    const view = await renderModal();
    const input = screen.getByPlaceholderText(PLACEHOLDER);
    fireEvent.change(input, { target: { value: 'こんにちは' } });
    fireEvent.keyDown(input, { key: 'Enter', isComposing: true });
    expect(streamAIChat).not.toHaveBeenCalled();
    view.unmount();
  });
});
