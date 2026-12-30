// The right side shows one thing at a time. When Runs, the comments or a rail
// panel docked there replaces the AI assistant, or the window has no room for
// it, the assistant is kept mounted out of sight: its reply finishes and is
// saved, its unsent message and files wait, and the AI button says what
// happened meanwhile. A comment being typed survives the same replacement.

import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { getDefaultStore, useAtomValue } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { streamAIChat } from '../api/aiChat';
import { RightDock, type RightDockProps } from '../components/layout/EditorShell';
import TopBar from '../components/layout/TopBar';
import {
  IDLE_ASSISTANT_REPLY,
  assistantKeptAtom,
  assistantReplyAtom,
  rightDockAtom,
} from '../features/layout/dockLayout';
import {
  closeRightDock,
  openPanel,
  setPanelSide,
  setRunsDrawerOpen,
  toggleAIDrawer,
  toggleComments,
  toggleRunsDrawer,
} from '../features/layout/layoutActions';
import { assistantMarkAtom, shellLayoutAtom } from '../features/layout/shellLayout';
import { revealRunsOnStart } from '../features/runs/runProgress';
import { setLanguage } from '../i18n';
import { setSetting } from '../settings/store';
import { cloudConfigAtom, type CloudConfig } from '../state/appAtoms';
import {
  aiDrawerWidthAtom,
  editorBoundsAtom,
  floatingPanelsAtom,
  lastDockSideAtom,
  openPanelsAtom,
  rightDockedPanelsAtom,
} from '../state/layoutAtoms';
import { hasOpenOverlay } from '../state/overlays';
import type { Workflow } from '../types';
import { installTestCommands, type TestCommands } from './helpers/commands';
// The shell loads these when the right side first shows them, and the language on the first
// switch to it. They are loaded here, where no case waits a limited time for them.
import '../components/modals/AIWorkflowModal';
import '../collab/CommentsPanel';
import '../components/layout/RunsDrawer';
import '../i18n/locales/es';

vi.mock('../api/client', () => ({
  ApiError: class ApiError extends Error {},
  apiGet: vi.fn(() => Promise.resolve({ skills: [] })),
  apiPost: vi.fn(() => Promise.resolve({})),
}));
vi.mock('../api/aiChat', () => ({ streamAIChat: vi.fn() }));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));
vi.mock('../components/layout/RunsDrawer', () => ({
  default: ({ onClose }: { onClose: () => void }) => (
    <aside className="runs-drawer" aria-label="Runs"><input aria-label="Filter runs" /><button type="button" onClick={onClose}>Close runs</button></aside>
  ),
}));

/** Replies the test finishes by hand; each one ends early only if its request is aborted. */
interface PendingReply { signal: AbortSignal; finish(): void }
let replies: PendingReply[] = [];

const store = getDefaultStore();
const PLACEHOLDER = 'Ask about workflows...';
const workflow: Workflow = { id: 'wf-kept', version: '2.0', app: 'bionodulo', name: 'Kept', description: '', nodes: [], edges: [] };
// Drafts are kept per workflow for the whole page's life: each test gets a workflow of its own.
let commentsWorkflowId = 'wf-kept';
const comments = {
  get workflowId() { return commentsWorkflowId; },
  comments: [{
    id: 'c1', workflow_id: 'wf-kept', node_id: null, user_id: 'u2', user_name: 'Ada', user_color: '#7c3aed',
    content: 'Check the trimming step', parent_id: null, resolved: false,
    created_at: new Date().toISOString(), updated_at: new Date().toISOString(), replies: [],
  }],
  currentUser: { id: 'u1', name: 'Mika', color: '#0d9488' },
  focusNode: vi.fn(),
  onAddComment: vi.fn(),
  onResolveComment: vi.fn(),
  onDeleteComment: vi.fn(),
} as unknown as RightDockProps['comments'];

/** The right side as the shell draws it, from the real layout. */
function Shell() {
  const layout = useAtomValue(shellLayoutAtom);
  return (
    <RightDock
      dock={layout.rightDock}
      assistantKept={layout.assistantKept}
      runs={{} as RightDockProps['runs']}
      comments={comments}
      workflow={workflow}
      applyWorkflow={() => undefined}
      aiDrawerRef={() => undefined}
    />
  );
}

function resetLayout() {
  store.set(openPanelsAtom, []);
  store.set(rightDockAtom, null);
  store.set(assistantKeptAtom, false);
  store.set(assistantReplyAtom, IDLE_ASSISTANT_REPLY);
  store.set(rightDockedPanelsAtom, {});
  store.set(floatingPanelsAtom, {});
  store.set(lastDockSideAtom, 'left');
  store.set(aiDrawerWidthAtom, 0);
  store.set(editorBoundsAtom, { windowWidth: 1440, width: 1376, height: 700 });
}

const box = () => screen.getByPlaceholderText<HTMLInputElement>(PLACEHOLDER);
const drawer = () => document.querySelector<HTMLElement>('.ai-drawer');

/** Sends a question; resolves with the request's signal once the reply is on its way. */
async function ask(question: string): Promise<PendingReply> {
  fireEvent.change(box(), { target: { value: question } });
  fireEvent.click(screen.getByRole('button', { name: 'Send' }));
  await waitFor(() => expect(replies).toHaveLength(1));
  return replies[0];
}

async function attach(name: string) {
  fireEvent.change(drawer()!.querySelector('input[type="file"]')!, { target: { files: [new File(['data'], name, { type: 'text/csv' })] } });
  await screen.findByText(name);
}

/** Every saved chat session of this browser, as text. */
function savedSessions(): string {
  return Object.keys(localStorage).filter(key => key.startsWith('bionodulo-ai-sessions')).map(key => localStorage.getItem(key)).join('\n');
}

let commands: TestCommands;

beforeEach(async () => {
  await setLanguage('en');
  localStorage.clear();
  resetLayout();
  replies = [];
  commentsWorkflowId = `wf-${expect.getState().currentTestName}`;
  Element.prototype.scrollIntoView = vi.fn();
  store.set(cloudConfigAtom, { editorMode: false } as CloudConfig);
  vi.mocked(streamAIChat).mockReset().mockImplementation((_request, onStep, signal) => new Promise<void>((resolve, reject) => {
    signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')), { once: true });
    replies.push({
      signal: signal!,
      finish: () => {
        onStep({ type: 'reply', content: 'Reply finished out of sight' } as Parameters<typeof onStep>[0]);
        resolve();
      },
    });
  }));
  commands = installTestCommands({ services: { toggleAI: toggleAIDrawer, toggleRunsDrawer } });
});

afterEach(() => {
  cleanup();
  commands.dispose();
  setSetting('bionodulo.runs.openOnRun', false);
  resetLayout();
  store.set(cloudConfigAtom, null);
});

/** Every way something else takes the right side, or the room, from the assistant. */
const replacements: Array<[string, () => void, () => HTMLElement | null]> = [
  ['the Runs button', () => toggleRunsDrawer(), () => document.querySelector('.right-dock-kept')],
  ['the comments button', () => toggleComments(), () => document.querySelector('.right-dock-kept')],
  ['"Show results" on a run message, or a run the MCP host opens', () => setRunsDrawerOpen(true), () => document.querySelector('.right-dock-kept')],
  ['a run start with "open Runs when a run starts" on', () => {
    setSetting('bionodulo.runs.openOnRun', true);
    revealRunsOnStart();
  }, () => document.querySelector('.right-dock-kept')],
  ['a rail panel docked on the right', () => {
    setPanelSide('environments', 'right');
    openPanel('environments');
  }, () => document.querySelector('.right-dock-kept')],
  ['a window too narrow for both sides', () => {
    store.set(aiDrawerWidthAtom, 420);
    store.set(editorBoundsAtom, { windowWidth: 800, width: 736, height: 700 });
    openPanel('data');
  }, () => document.querySelector('.right-dock.is-collapsed[data-dock="ai"]')],
];

describe('an assistant that something else replaced', () => {
  it.each(replacements)('finishes its reply and keeps its draft when %s takes over', async (_path, replace, hiddenFrame) => {
    render(<Shell />);
    act(() => toggleAIDrawer());
    await screen.findByPlaceholderText(PLACEHOLDER);
    const reply = await ask('FIRST_QUESTION');
    await attach('KEPT_ATTACHMENT.csv');
    const shown = drawer();

    act(() => replace());
    // Still mounted, the same chat, out of sight and inert; nothing else shows it.
    expect(drawer()).toBe(shown);
    const frame = hiddenFrame();
    expect(frame).not.toBeNull();
    expect(frame).toContainElement(shown);
    expect(frame).toHaveAttribute('inert');
    expect(frame).toHaveAttribute('aria-hidden', 'true');
    expect(document.querySelectorAll('.right-dock:not(.is-collapsed)').length).toBeLessThanOrEqual(1);
    expect(document.querySelector('.right-dock:not(.is-collapsed) .ai-drawer')).toBeNull();
    expect(reply.signal.aborted).toBe(false);
    expect(store.get(assistantMarkAtom)).toBe('replying');

    // The reply arrives out of sight and is saved with the conversation.
    await act(async () => { reply.finish(); });
    expect(store.get(assistantMarkAtom)).toBe('replied');
    await waitFor(() => expect(savedSessions()).toContain('Reply finished out of sight'));

    // The AI button shows it again, with everything where it was.
    act(() => toggleAIDrawer());
    expect(drawer()).toBe(shown);
    expect(shown!.closest('[inert]')).toBeNull();
    expect(screen.getByText('Reply finished out of sight')).toBeInTheDocument();
    expect(screen.getByText('KEPT_ATTACHMENT.csv')).toBeInTheDocument();
    expect(store.get(assistantMarkAtom)).toBeNull();

    // An unsent message waits the same way.
    fireEvent.change(box(), { target: { value: 'UNSENT_MESSAGE' } });
    act(() => replace());
    expect(drawer()).toBe(shown);
    act(() => toggleAIDrawer());
    expect(box()).toHaveValue('UNSENT_MESSAGE');
    expect(screen.getByText('KEPT_ATTACHMENT.csv')).toBeInTheDocument();
    expect(streamAIChat).toHaveBeenCalledOnce();
  });

  it('ends the reply and the chat when it is closed on purpose', async () => {
    render(<Shell />);
    act(() => toggleAIDrawer());
    await screen.findByPlaceholderText(PLACEHOLDER);
    const first = await ask('CLOSED_FROM_ITS_BUTTON');
    fireEvent.click(within(drawer()!).getByTitle('Close'));
    expect(first.signal.aborted).toBe(true);
    expect(drawer()).toBeNull();
    expect(store.get(assistantKeptAtom)).toBe(false);

    replies = [];
    act(() => toggleAIDrawer());
    await screen.findByPlaceholderText(PLACEHOLDER);
    const second = await ask('CLOSED_FROM_THE_AI_BUTTON');
    act(() => toggleAIDrawer());
    expect(second.signal.aborted).toBe(true);
    expect(drawer()).toBeNull();
  });

  it('has no say over keys while it is out of sight', async () => {
    render(<Shell />);
    act(() => toggleAIDrawer());
    await screen.findByPlaceholderText(PLACEHOLDER);
    fireEvent.change(box(), { target: { value: 'UNSENT_MESSAGE' } });
    act(() => toggleRunsDrawer());

    const kept = document.querySelector('.right-dock-kept')!;
    expect(kept).toHaveAttribute('inert');
    expect(kept).not.toHaveClass('right-dock');
    // A key aimed at it is not the Runs panel's: Runs stays, and so does the draft.
    fireEvent.keyDown(box(), { key: 'Escape' });
    expect(store.get(rightDockAtom)).toBe('runs');
    // Escape in the Runs panel closes Runs only; the assistant stays kept.
    fireEvent.keyDown(await screen.findByRole('textbox', { name: 'Filter runs' }), { key: 'Escape' });
    expect(store.get(rightDockAtom)).toBeNull();
    expect(store.get(assistantKeptAtom)).toBe(true);
    expect(box()).toHaveValue('UNSENT_MESSAGE');
  });

  it('leaves its own window while it is out of sight, and comes back in it with the reply', async () => {
    render(<Shell />);
    act(() => toggleAIDrawer());
    await screen.findByPlaceholderText(PLACEHOLDER);
    await act(async () => { fireEvent.click(screen.getByTitle('Open in window')); });
    expect(screen.getByRole('dialog', { name: 'AI Workflow Assistant' })).toHaveClass('ai-popout');
    const reply = await ask('ASKED_IN_THE_WINDOW');

    act(() => setRunsDrawerOpen(true));
    expect(document.querySelector('.ai-popout')).toBeNull();
    expect(hasOpenOverlay()).toBe(false);
    expect(document.querySelector('.right-dock-kept .ai-drawer')).not.toBeNull();
    expect(reply.signal.aborted).toBe(false);
    await act(async () => { reply.finish(); });

    act(() => toggleAIDrawer());
    const window = screen.getByRole('dialog', { name: 'AI Workflow Assistant' });
    expect(window).toHaveClass('ai-popout');
    expect(within(window).getByText('Reply finished out of sight')).toBeInTheDocument();
  });
});

describe('the AI button', () => {
  it('says a reply is on its way, then that it arrived, until the assistant is shown', async () => {
    render(<><TopBar /><Shell /></>);
    const button = () => document.querySelector<HTMLElement>('.topbar .btn-ai')!;
    const mark = () => button().querySelector('.btn-ai-mark');
    expect(button()).toHaveAccessibleName('AI Assistant (Ctrl+Shift+A)');

    fireEvent.click(button());
    await screen.findByPlaceholderText(PLACEHOLDER);
    const reply = await ask('A_SLOW_QUESTION');
    // Shown: no mark while the reply streams in view.
    expect(mark()).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Run options' }));
    fireEvent.click(screen.getByRole('menuitem', { name: /^History/ }));
    expect(store.get(rightDockAtom)).toBe('runs');
    expect(mark()).toHaveAttribute('data-mark', 'replying');
    expect(mark()).toHaveAttribute('aria-hidden', 'true');
    expect(button()).toHaveAccessibleName('AI Assistant, reply on its way (Ctrl+Shift+A)');
    expect(button()).toHaveAttribute('title', 'AI Assistant, reply on its way (Ctrl+Shift+A)');
    expect(button()).toHaveAttribute('aria-pressed', 'false');

    await act(async () => { reply.finish(); });
    expect(mark()).toHaveAttribute('data-mark', 'replied');
    expect(button()).toHaveAccessibleName('AI Assistant, new reply (Ctrl+Shift+A)');
    await act(() => setLanguage('es'));
    expect(button()).toHaveAccessibleName('Asistente de IA, respuesta nueva (Ctrl+Shift+A)');
    await act(() => setLanguage('en'));

    fireEvent.click(button());
    expect(store.get(rightDockAtom)).toBe('ai');
    expect(mark()).toBeNull();
    expect(button()).toHaveAccessibleName('AI Assistant (Ctrl+Shift+A)');
    expect(screen.getByText('Reply finished out of sight')).toBeInTheDocument();
  });

  it('shows no mark for a reply that finished in view before the assistant was replaced', async () => {
    render(<Shell />);
    act(() => toggleAIDrawer());
    await screen.findByPlaceholderText(PLACEHOLDER);
    const reply = await ask('A_QUICK_QUESTION');
    await act(async () => { reply.finish(); });
    act(() => toggleRunsDrawer());
    expect(store.get(assistantKeptAtom)).toBe(true);
    expect(store.get(assistantMarkAtom)).toBeNull();
  });
});

describe('a comment being typed', () => {
  const field = () => screen.getByPlaceholderText<HTMLTextAreaElement>('New comment... Use @name to mention');
  /** The field once the comments, a lazily loaded part, are drawn for the first time. */
  const firstField = () => screen.findByPlaceholderText<HTMLTextAreaElement>('New comment... Use @name to mention');
  const replyField = () => screen.getByPlaceholderText<HTMLTextAreaElement>('Write a reply...');

  it('is still there after Runs or the assistant replaced the comments', async () => {
    render(<Shell />);
    act(() => toggleComments());
    fireEvent.change(await firstField(), { target: { value: 'HALF_A_COMMENT' } });
    fireEvent.click(screen.getByRole('button', { name: 'Reply' }));
    fireEvent.change(replyField(), { target: { value: 'HALF_A_REPLY' } });

    act(() => toggleRunsDrawer());
    expect(screen.queryByPlaceholderText('New comment... Use @name to mention')).not.toBeInTheDocument();
    act(() => toggleComments());
    expect(field()).toHaveValue('HALF_A_COMMENT');
    expect(replyField()).toHaveValue('HALF_A_REPLY');

    act(() => toggleAIDrawer());
    await screen.findByPlaceholderText(PLACEHOLDER);
    act(() => toggleComments());
    expect(field()).toHaveValue('HALF_A_COMMENT');

    // Posting clears what was posted.
    fireEvent.click(screen.getByRole('button', { name: 'Post comment' }));
    expect(comments.onAddComment).toHaveBeenCalledWith('HALF_A_COMMENT', null, null);
    act(() => toggleRunsDrawer());
    act(() => toggleComments());
    expect(field()).toHaveValue('');
    expect(replyField()).toHaveValue('HALF_A_REPLY');
  });

  it('keeps the panel open on Escape while the field holds text, and closes it once the field is empty', async () => {
    render(<Shell />);
    act(() => toggleComments());
    (await firstField()).focus();
    fireEvent.change(field(), { target: { value: 'HALF_A_COMMENT' } });
    fireEvent.keyDown(field(), { key: 'Escape' });
    expect(store.get(rightDockAtom)).toBe('comments');
    expect(field()).toHaveValue('HALF_A_COMMENT');

    fireEvent.click(screen.getByRole('button', { name: 'Reply' }));
    fireEvent.change(replyField(), { target: { value: 'HALF_A_REPLY' } });
    fireEvent.keyDown(replyField(), { key: 'Escape' });
    expect(store.get(rightDockAtom)).toBe('comments');

    fireEvent.change(field(), { target: { value: '' } });
    fireEvent.keyDown(field(), { key: 'Escape' });
    expect(store.get(rightDockAtom)).toBeNull();
    // What was typed in the reply is kept for when the comments open again.
    act(() => toggleComments());
    expect(replyField()).toHaveValue('HALF_A_REPLY');
    act(() => closeRightDock('comments'));
  });
});
