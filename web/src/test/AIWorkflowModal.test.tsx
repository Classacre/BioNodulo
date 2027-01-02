import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import { apiGet, apiPost, ApiError } from '../api/client';
import { streamAIChat } from '../api/aiChat';
import { Provider, createStore, getDefaultStore, useAtomValue } from 'jotai';
import type { AssistantService } from '@bionodulo/contract';
import { setSetting } from '../settings/store';
import { cloudAccountAtom, cloudAskAgainAtom, cloudConfigAtom, type CloudConfig } from '../state/appAtoms';
import { cloudInviteSessionAtom, type CloudInviteSession } from '../auth/inviteSession';
import type { Workflow } from '../types';
// Everything the cases below reach for with `await import`, loaded once, here:
// compiling a module belongs to no case's time, and the first case used to pay
// fifteen seconds of its limit for it. The mocks are hoisted above these, so
// they still hold, and the `await import` lines inside the cases now answer at
// once.
import '../components/layout/EditorShell';
import '../components/modals/AIWorkflowModal';
import '../components/ui';
import '../components/ui/Dialog';
import '../features/layout/dockLayout';
import '../features/layout/layoutActions';
import '../features/runFeedback/runFeedback';
import '../features/runs/runOwnership';
import '../i18n';
import '../state/overlays';
import './helpers/commands';

// A findBy's default of one second is a race with whatever else runs on this
// machine, not a limit. These waits are for something to appear, so the limit
// only ends a case that will never see it.
const APPEARS_MS = 30_000;


vi.mock('../api/client', () => {
  class ApiError extends Error {
    constructor(message: string, public status: number, _statusText: string, public body: unknown) {
      super(message);
    }
  }

  return {
    ApiError,
    apiGet: vi.fn(() => Promise.resolve({ skills: [] })),
    apiPost: vi.fn((_path: string, _json?: unknown, init?: { signal?: AbortSignal }) =>
      new Promise((_resolve, reject) => {
        if (init?.signal?.aborted) {
          reject(new DOMException('Aborted', 'AbortError'));
          return;
        }
        init?.signal?.addEventListener(
          'abort',
          () => reject(new DOMException('Aborted', 'AbortError')),
          { once: true },
        );
      }),
    ),
  };
});

vi.mock('../api/aiChat', () => ({
  streamAIChat: vi.fn(async (request: unknown, onStep: (step: { type: string; content: string }) => void, signal: AbortSignal) => {
    const data = await vi.mocked(apiPost)('/ai/chat/stream', request, { signal }) as { steps?: Array<{ type: string; content: string }> };
    for (const step of data?.steps || []) onStep(step);
  }),
}));

const loggingMock = vi.hoisted(() => ({
  logError: vi.fn(),
}));

vi.mock('../state/logging', () => loggingMock);

function workflow(partial: Partial<Workflow> = {}): Workflow {
  return {
    id: partial.id,
    version: partial.version ?? '2.0',
    app: partial.app ?? 'BioNodulo',
    name: partial.name ?? 'Test workflow',
    description: partial.description ?? '',
    nodes: partial.nodes ?? [],
    edges: partial.edges ?? [],
    outputs: partial.outputs ?? {},
    environment: partial.environment,
    dependencies: partial.dependencies,
  };
}

function cloudConfig(team: string, user = 'user-a'): CloudConfig {
  return { editorMode: true, user: { id: user }, team: { id: team } } as CloudConfig;
}

function privateSessions(marker: string) {
  return [{ id: marker, name: marker, createdAt: 1, turns: [
    { role: 'user', content: marker, files: [{ name: `${marker}.csv`, mime_type: 'text/csv', content: 'data:text/csv;base64,cHJpdmF0ZQ==' }] },
    { role: 'assistant', steps: [{ type: 'propose_changes', content: '', workflow: workflow({ name: `${marker} proposal` }) }] },
  ] }];
}

describe('AIWorkflowModal i18n', () => {
  beforeEach(() => {
    loggingMock.logError.mockReset();
    Element.prototype.scrollIntoView = vi.fn();
    vi.mocked(streamAIChat).mockClear();
    getDefaultStore().set(cloudConfigAtom, { editorMode: false } as CloudConfig);
    getDefaultStore().set(cloudInviteSessionAtom, null);
  });

  afterEach(() => {
  });

  it('preserves the drafts and attachments of an assistant that is out of sight and disables hidden popout Escape', async () => {
    const { setLanguage } = await import('../i18n'); await setLanguage('en');
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const { hasOpenOverlay } = await import('../state/overlays');
    const { installTestCommands } = await import('./helpers/commands');
    // Ctrl+Z reaches the graph only when no overlay is in the way.
    const commands = installTestCommands(); onTestFinished(commands.dispose);
    const onGraphUndo = commands.services.undo;
    const store = createStore(); store.set(cloudConfigAtom, { editorMode: false } as CloudConfig);
    const wf = workflow();
    // The right dock keeps the assistant mounted while the window has no room for it.
    const content = (hidden: boolean) => <Provider store={store}><div className="right-dock" inert={hidden}>
      <AIWorkflowModal workflow={wf} presentationHidden={hidden} onClose={() => undefined} onApplyWorkflow={() => undefined} />
    </div></Provider>;
    const view = render(content(false));
    fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), { target: { value: 'UNSENT_CONSOLE_DRAFT' } });
    fireEvent.change(view.container.querySelector('input[type="file"]')!, { target: { files: [new File(['data'], 'UNSENT_CONSOLE.csv', { type: 'text/csv' })] } });
    await screen.findByText('UNSENT_CONSOLE.csv', undefined, { timeout: APPEARS_MS });
    await act(async () => { fireEvent.click(screen.getByTitle('Open in window')); await Promise.resolve(); });
    expect(screen.getByRole('dialog', { name: 'AI Workflow Assistant' })).toHaveClass('ai-popout');
    expect(hasOpenOverlay()).toBe(true);
    fireEvent.keyDown(document.body, { key: 'z', ctrlKey: true }); expect(onGraphUndo).not.toHaveBeenCalled();
    await act(async () => { view.rerender(content(true)); await Promise.resolve(); });
    expect(view.container.querySelector('.right-dock')).toHaveAttribute('inert');
    // While it is out of sight, the window is not shown and claims nothing.
    expect(document.querySelector('.ai-popout')).toBeNull();
    expect(hasOpenOverlay()).toBe(false);
    fireEvent.keyDown(document.body, { key: 'z', ctrlKey: true }); expect(onGraphUndo).toHaveBeenCalledOnce();
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
    await act(async () => { view.rerender(content(false)); await Promise.resolve(); });
    // The Escape pressed while it was hidden did not put it back in the drawer.
    expect(document.querySelector('.ai-popout')).not.toBeNull();
    expect(hasOpenOverlay()).toBe(true);
    fireEvent.keyDown(document.body, { key: 'z', ctrlKey: true }); expect(onGraphUndo).toHaveBeenCalledOnce();
    expect(screen.getByPlaceholderText('Ask about workflows...')).toHaveValue('UNSENT_CONSOLE_DRAFT');
    expect(screen.getByText('UNSENT_CONSOLE.csv')).toBeInTheDocument();
    await act(async () => { fireEvent.keyDown(document.activeElement!, { key: 'Escape' }); await Promise.resolve(); });
    expect(document.querySelector('.ai-popout')).toBeNull();
    expect(view.container.querySelector('.ai-drawer')).not.toBeNull();
    expect(hasOpenOverlay()).toBe(false);
    view.unmount();
  });

  it('stays open on Escape in the right dock while it holds an unsent message or a reply is on its way', async () => {
    const { setLanguage } = await import('../i18n'); await setLanguage('en');
    const { RightDock } = await import('../components/layout/EditorShell');
    const { rightDockAtom } = await import('../features/layout/dockLayout');
    const { closeRightDock, openRightDock } = await import('../features/layout/layoutActions');
    // The dock loads the assistant when it is first opened; how long that takes is not what this is about.
    await import('../components/modals/AIWorkflowModal');
    type DockProps = Parameters<typeof RightDock>[0];
    const store = getDefaultStore();
    onTestFinished(() => closeRightDock('ai'));
    const wf = workflow();
    function Dock() {
      const id = useAtomValue(rightDockAtom);
      return (
        <RightDock
          dock={id && { id, collapsed: false }}
          runs={{} as DockProps['runs']}
          comments={{} as DockProps['comments']}
          workflow={wf}
          applyWorkflow={() => undefined}
          aiDrawerRef={() => undefined}
        />
      );
    }
    // What the canvas would do with the key (leave a subgraph, close a node's log).
    const onWindowKey = vi.fn();
    window.addEventListener('keydown', onWindowKey);
    onTestFinished(() => window.removeEventListener('keydown', onWindowKey));
    const view = render(<><header className="topbar"><button type="button" className="btn-ai">AI</button></header><Dock /></>);
    act(() => openRightDock('ai'));
    const box = () => screen.getByPlaceholderText<HTMLInputElement>('Ask about workflows...');
    await screen.findByPlaceholderText('Ask about workflows...', undefined, { timeout: APPEARS_MS });

    // An unsent message: the key is not the dock's, in the box or on a button beside it.
    box().focus();
    fireEvent.change(box(), { target: { value: 'UNSENT_DOCK_QUESTION' } });
    fireEvent.keyDown(box(), { key: 'Escape' });
    expect(store.get(rightDockAtom)).toBe('ai');
    expect(box()).toHaveValue('UNSENT_DOCK_QUESTION');
    expect(box()).toHaveFocus();
    fireEvent.keyDown(screen.getByRole('button', { name: 'Send' }), { key: 'Escape' });
    expect(store.get(rightDockAtom)).toBe('ai');
    expect(box()).toHaveValue('UNSENT_DOCK_QUESTION');

    // An attached file alone is unsent too.
    fireEvent.change(box(), { target: { value: '' } });
    fireEvent.change(view.container.querySelector('input[type="file"]')!, { target: { files: [new File(['data'], 'UNSENT_DOCK.csv', { type: 'text/csv' })] } });
    await screen.findByText('UNSENT_DOCK.csv', undefined, { timeout: APPEARS_MS });
    fireEvent.keyDown(box(), { key: 'Escape' });
    expect(store.get(rightDockAtom)).toBe('ai');
    expect(screen.getByText('UNSENT_DOCK.csv')).toBeInTheDocument();

    // A reply on its way: Escape does not close the assistant, so the request is not aborted.
    fireEvent.change(box(), { target: { value: 'SENT_DOCK_QUESTION' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    const stop = (await screen.findAllByRole('button', { name: /Stop/ }, { timeout: APPEARS_MS }))[0];
    const signal = vi.mocked(streamAIChat).mock.calls.at(-1)![2];
    expect(box()).toHaveValue('');
    stop.focus();
    fireEvent.keyDown(stop, { key: 'Escape' });
    fireEvent.keyDown(box(), { key: 'Escape' });
    expect(store.get(rightDockAtom)).toBe('ai');
    expect(signal.aborted).toBe(false);
    expect(onWindowKey).not.toHaveBeenCalled();

    // Nothing unsent and nothing in flight: Escape closes the assistant and the AI button has the focus.
    fireEvent.click(stop);
    expect(await screen.findByText('Stopped by user.')).toBeInTheDocument();
    box().focus();
    fireEvent.keyDown(box(), { key: 'Escape' });
    expect(store.get(rightDockAtom)).toBeNull();
    expect(view.container.querySelector('.right-dock')).toBeNull();
    expect(screen.getByRole('button', { name: 'AI' })).toHaveFocus();
  });

  it('tells the AI button about a reply that is on its way, or arrived while it was out of sight', async () => {
    const { setLanguage } = await import('../i18n'); await setLanguage('en');
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const { assistantReplyAtom } = await import('../features/layout/dockLayout');
    let finish!: () => void;
    vi.mocked(streamAIChat).mockImplementation((_request, onStep) => new Promise<void>(resolve => {
      finish = () => { onStep({ type: 'reply', content: 'Arrived' }); resolve(); };
    }));
    onTestFinished(() => { vi.mocked(streamAIChat).mockReset(); });
    const store = createStore(); store.set(cloudConfigAtom, { editorMode: false } as CloudConfig);
    const content = (hidden: boolean) => <Provider store={store}>
      <AIWorkflowModal workflow={workflow()} presentationHidden={hidden} onClose={() => undefined} onApplyWorkflow={() => undefined} />
    </Provider>;
    const view = render(content(false));
    const send = async (question: string) => {
      fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), { target: { value: question } });
      await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Send' })); });
    };

    // A reply that starts and ends in view leaves nothing unseen.
    await send('In view');
    expect(store.get(assistantReplyAtom)).toEqual({ running: true, unseen: false });
    await act(async () => { finish(); });
    expect(store.get(assistantReplyAtom)).toEqual({ running: false, unseen: false });

    // One that ends out of sight is unseen until the assistant is shown again.
    await send('Out of sight');
    view.rerender(content(true));
    expect(store.get(assistantReplyAtom)).toEqual({ running: true, unseen: false });
    await act(async () => { finish(); });
    expect(store.get(assistantReplyAtom)).toEqual({ running: false, unseen: true });
    view.rerender(content(false));
    expect(store.get(assistantReplyAtom)).toEqual({ running: false, unseen: false });

    // Closed, it says nothing any more.
    view.rerender(content(true));
    await send('Hidden again');
    view.unmount();
    expect(store.get(assistantReplyAtom)).toEqual({ running: false, unseen: false });
  });

  it('keeps the popped-out window open when Escape cancels a session rename, and traps focus in it', async () => {
    const { setLanguage } = await import('../i18n'); await setLanguage('en');
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const view = render(<>
      <button type="button">Behind</button>
      <AIWorkflowModal workflow={workflow()} onClose={() => undefined} onApplyWorkflow={() => undefined} />
    </>);
    await act(async () => { fireEvent.click(screen.getByTitle('Open in window')); await Promise.resolve(); });
    const popout = screen.getByRole('dialog', { name: 'AI Workflow Assistant' });
    expect(popout).toHaveAttribute('aria-modal', 'true');
    // It opens on the message field.
    expect(screen.getByPlaceholderText('Ask about workflows...')).toHaveFocus();

    // Focus that strays behind the window is brought back into it.
    act(() => { screen.getByRole('button', { name: 'Behind' }).focus(); });
    expect(popout.contains(document.activeElement)).toBe(true);

    fireEvent.click(popout.querySelector<HTMLButtonElement>('.ai-session-item button[title="Rename"]')!);
    const rename = popout.querySelector<HTMLInputElement>('.ai-session-item input')!;
    await act(async () => { fireEvent.keyDown(rename, { key: 'Escape' }); await Promise.resolve(); });
    expect(popout.querySelector('.ai-session-item input')).toBeNull();
    expect(document.querySelector('.ai-popout')).not.toBeNull();

    // A click beside the window puts the chat back in the drawer.
    const backdrop = popout.parentElement!;
    await act(async () => { fireEvent.mouseDown(backdrop); fireEvent.click(backdrop); await Promise.resolve(); });
    expect(document.querySelector('.ai-popout')).toBeNull();
    expect(view.container.querySelector('.ai-drawer')).not.toBeNull();
    view.unmount();
  });

  it('lets a dialog opened over the popped-out window take Escape alone', async () => {
    const { setLanguage } = await import('../i18n'); await setLanguage('en');
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const { Dialog } = await import('../components/ui/Dialog');
    const content = (dialogOpen: boolean, onDialogClose: () => void) => <>
      <AIWorkflowModal workflow={workflow()} onClose={() => undefined} onApplyWorkflow={() => undefined} />
      {dialogOpen && <Dialog title="Over the window" onClose={onDialogClose}><button type="button">Inside</button></Dialog>}
    </>;
    const onDialogClose = vi.fn();
    const view = render(content(false, onDialogClose));
    await act(async () => { fireEvent.click(screen.getByTitle('Open in window')); await Promise.resolve(); });
    expect(document.querySelector('.ai-popout')).not.toBeNull();

    view.rerender(content(true, onDialogClose));
    const inside = screen.getByRole('button', { name: 'Inside' });
    act(() => { inside.focus(); });

    await act(async () => { fireEvent.keyDown(inside, { key: 'Escape' }); await Promise.resolve(); });
    expect(onDialogClose).toHaveBeenCalledOnce();
    expect(document.querySelector('.ai-popout')).not.toBeNull();

    view.rerender(content(false, onDialogClose));
    await act(async () => { fireEvent.keyDown(document.body, { key: 'Escape' }); await Promise.resolve(); });
    expect(document.querySelector('.ai-popout')).toBeNull();
    view.unmount();
  });

  it('never restores unowned legacy or other account/team chats into cloud guest or unknown contexts', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const store = createStore();
    localStorage.setItem('bionodulo-ai-sessions', JSON.stringify(privateSessions('LEGACY_PRIVATE')));
    localStorage.setItem('bionodulo-ai-sessions.cloud.user-a.team-a', JSON.stringify(privateSessions('TEAM_PRIVATE')));
    store.set(cloudConfigAtom, null);
    render(<Provider store={store}><AIWorkflowModal workflow={workflow()} onClose={() => undefined} onApplyWorkflow={() => undefined} /></Provider>);
    expect(screen.queryByText('LEGACY_PRIVATE')).not.toBeInTheDocument();
    act(() => store.set(cloudConfigAtom, { editorMode: true, user: null, team: null } as CloudConfig));
    expect(screen.queryByText('LEGACY_PRIVATE')).not.toBeInTheDocument();
    expect(screen.queryByText('TEAM_PRIVATE')).not.toBeInTheDocument();
    expect(screen.queryByText('TEAM_PRIVATE.csv')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Apply Changes' })).not.toBeInTheDocument();
    expect(JSON.parse(localStorage.getItem('bionodulo-ai-sessions')!)[0].name).toBe('LEGACY_PRIVATE');
  });

  it('remounts cloud histories, drafts and pending attachments on in-page A→B→guest switches', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const store = createStore(); store.set(cloudConfigAtom, cloudConfig('team-a'));
    localStorage.setItem('bionodulo-ai-sessions.cloud.user-a.team-a', JSON.stringify(privateSessions('TEAM_A')));
    localStorage.setItem('bionodulo-ai-sessions.cloud.user-a.team-b', JSON.stringify(privateSessions('TEAM_B')));
    localStorage.setItem('bionodulo-ai-sessions.cloud.other-user.team-a', JSON.stringify(privateSessions('OTHER_USER')));
    localStorage.setItem('bionodulo-ai-sessions.cloud.other-user.team-b', JSON.stringify(privateSessions('OTHER_ACCOUNT')));
    const view = render(<Provider store={store}><AIWorkflowModal workflow={workflow()} onClose={() => undefined} onApplyWorkflow={() => undefined} /></Provider>);
    expect(screen.getByText('TEAM_A')).toBeInTheDocument();
    expect(screen.queryByText('OTHER_USER')).not.toBeInTheDocument();
    fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), { target: { value: 'PRIVATE_DRAFT' } });
    fireEvent.change(view.container.querySelector('input[type="file"]')!, { target: { files: [new File(['private'], 'PENDING_A.csv', { type: 'text/csv' })] } });
    await screen.findByText('PENDING_A.csv');
    act(() => store.set(cloudConfigAtom, cloudConfig('team-b')));
    expect(screen.getByText('TEAM_B')).toBeInTheDocument();
    expect(screen.queryByText('TEAM_A')).not.toBeInTheDocument();
    expect(screen.queryByText('PENDING_A.csv')).not.toBeInTheDocument();
    expect(screen.queryByDisplayValue('PRIVATE_DRAFT')).not.toBeInTheDocument();
    act(() => store.set(cloudConfigAtom, cloudConfig('team-b', 'other-user')));
    expect(screen.getByText('OTHER_ACCOUNT')).toBeInTheDocument();
    expect(screen.queryByText('TEAM_B')).not.toBeInTheDocument();
    act(() => store.set(cloudInviteSessionAtom, { member: false, workflowId: 'foreign' } as CloudInviteSession));
    expect(screen.queryByText('TEAM_B')).not.toBeInTheDocument();
    expect(screen.queryByText('OTHER_ACCOUNT')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Apply Changes' })).not.toBeInTheDocument();
    expect(JSON.parse(localStorage.getItem('bionodulo-ai-sessions.cloud.user-a.team-a')!)[0].turns[0].content).toBe('TEAM_A');
    expect(JSON.parse(localStorage.getItem('bionodulo-ai-sessions.cloud.user-a.team-b')!)[0].turns[0].content).toBe('TEAM_B');
  });

  it('aborts old ownership generation before paint and ignores a late proposal without applying or persisting it', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    let onLateStep!: Parameters<typeof streamAIChat>[1];
    let resolveLate!: () => void;
    let signal!: AbortSignal;
    vi.mocked(streamAIChat).mockImplementationOnce(async (_request, onStep, requestSignal) => {
      onLateStep = onStep; signal = requestSignal!;
      await new Promise<void>(resolve => { resolveLate = resolve; });
    });
    const store = createStore(); store.set(cloudConfigAtom, cloudConfig('team-a'));
    const apply = vi.fn();
    const view = render(<Provider store={store}><AIWorkflowModal workflow={workflow()} onClose={() => undefined} onApplyWorkflow={apply} /></Provider>);
    fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), { target: { value: 'TEAM_A_PENDING_PROMPT' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(signal.aborted).toBe(false);
    act(() => store.set(cloudConfigAtom, cloudConfig('team-b')));
    expect(signal.aborted).toBe(true);
    expect(screen.queryByText('TEAM_A_PENDING_PROMPT')).not.toBeInTheDocument();
    await act(async () => {
      onLateStep({ type: 'propose_changes', content: 'STALE_PRIVATE_PROPOSAL', workflow: workflow({ name: 'STALE_PRIVATE' }) as unknown as Record<string, unknown> });
      resolveLate();
    });
    expect(screen.queryByText('STALE_PRIVATE_PROPOSAL')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Apply Changes' })).not.toBeInTheDocument();
    expect(apply).not.toHaveBeenCalled();
    // Unmounting writes pending changes, each session to its own key.
    view.unmount();
    expect(localStorage.getItem('bionodulo-ai-sessions.cloud.user-a.team-a')).toContain('TEAM_A_PENDING_PROMPT');
    expect(localStorage.getItem('bionodulo-ai-sessions.cloud.user-a.team-b')).not.toBeNull();
    expect(localStorage.getItem('bionodulo-ai-sessions.cloud.user-a.team-b')).not.toContain('TEAM_A_PENDING_PROMPT');
    expect(localStorage.getItem('bionodulo-ai-sessions.cloud.user-a.team-b')).not.toContain('STALE_PRIVATE');
  });

  it('clears transient guest proposals and attachments across workflows even when the invite object is reused', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const store = createStore(); store.set(cloudConfigAtom, cloudConfig('team-a'));
    store.set(cloudInviteSessionAtom, { member: false, workflowId: 'foreign-a' } as CloudInviteSession);
    let resolveLate!: () => void;
    let signal!: AbortSignal;
    vi.mocked(streamAIChat).mockImplementationOnce(async (_request, onStep, requestSignal) => {
      signal = requestSignal!;
      onStep({ type: 'propose_changes', content: '', workflow: workflow({ name: 'Private guest proposal' }) as unknown as Record<string, unknown> });
      await new Promise<void>(resolve => { resolveLate = resolve; });
    });
    const apply = vi.fn();
    const view = render(<Provider store={store}><AIWorkflowModal workflow={workflow({ id: 'foreign-a' })} onClose={() => undefined} onApplyWorkflow={apply} /></Provider>);
    fireEvent.change(view.container.querySelector('input[type="file"]')!, { target: { files: [new File(['private'], 'GUEST_A.csv', { type: 'text/csv' })] } });
    await screen.findByText('GUEST_A.csv');
    fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), { target: { value: 'GUEST_A_PROMPT' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(screen.getByRole('button', { name: 'Apply Changes' })).toBeInTheDocument();
    view.rerender(<Provider store={store}><AIWorkflowModal workflow={workflow({ id: 'foreign-b' })} onClose={() => undefined} onApplyWorkflow={apply} /></Provider>);
    expect(signal.aborted).toBe(true);
    expect(screen.queryByText('GUEST_A_PROMPT')).not.toBeInTheDocument();
    expect(screen.queryByText('GUEST_A.csv')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Apply Changes' })).not.toBeInTheDocument();
    await act(async () => resolveLate());
    expect(apply).not.toHaveBeenCalled();
    expect((localStorage.getItem('bionodulo-ai-sessions.cloud.user-a.team-a') !== null)).toBe(false);
  });

  it('preserves a member conversation while switching workflow tabs within its own team', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const store = createStore(); store.set(cloudConfigAtom, cloudConfig('team-a'));
    localStorage.setItem('bionodulo-ai-sessions.cloud.user-a.team-a', JSON.stringify(privateSessions('MEMBER_CONVERSATION')));
    const view = render(<Provider store={store}><AIWorkflowModal workflow={workflow({ id: 'own-a' })} onClose={() => undefined} onApplyWorkflow={() => undefined} /></Provider>);
    view.rerender(<Provider store={store}><AIWorkflowModal workflow={workflow({ id: 'own-b' })} onClose={() => undefined} onApplyWorkflow={() => undefined} /></Provider>);
    expect(screen.getByText('MEMBER_CONVERSATION')).toBeInTheDocument();
    // Saved before proposals named their workflow: it is applied to the workflow it is shown on.
    expect(screen.getByRole('button', { name: 'Apply Changes' })).toBeInTheDocument();
  });

  it('offers a saved proposal only on the workflow it was made for, and the way there from another tab', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const store = createStore(); store.set(cloudConfigAtom, cloudConfig('team-a'));
    const sessions = privateSessions('MEMBER_CONVERSATION');
    Object.assign(sessions[0].turns[1].steps![0], { proposedFor: { id: 'own-a', name: 'Workflow A' } });
    localStorage.setItem('bionodulo-ai-sessions.cloud.user-a.team-a', JSON.stringify(sessions));
    const apply = vi.fn();
    const show = vi.fn();
    const tabs = [{ id: 'own-a', name: 'Workflow A (renamed)' }, { id: 'own-b', name: 'Workflow B' }];
    const modal = (id: string) => (
      <Provider store={store}>
        <AIWorkflowModal workflow={workflow({ id })} workflowTabs={tabs} onShowWorkflow={show} onClose={() => undefined} onApplyWorkflow={apply} />
      </Provider>
    );
    const view = render(modal('own-b'));
    expect(screen.queryByRole('button', { name: 'Apply Changes' })).not.toBeInTheDocument();
    // Named as its tab is named now.
    expect(screen.getByRole('note')).toHaveTextContent('Made for "Workflow A (renamed)". Apply it in that workflow’s tab.');
    fireEvent.click(screen.getByRole('button', { name: 'Go to Workflow A (renamed)' }));
    expect(show).toHaveBeenCalledWith('own-a');
    expect(apply).not.toHaveBeenCalled();

    view.rerender(modal('own-a'));
    expect(screen.queryByRole('note')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Apply Changes' }));
    expect(apply).toHaveBeenCalledTimes(1);
    // A proposal saved before the chat kept what it was made from says so by naming nothing.
    expect(apply).toHaveBeenCalledWith(expect.objectContaining({ name: 'MEMBER_CONVERSATION proposal' }), undefined);
    // The step keeps its workflow when the chat is saved again.
    await act(async () => { window.dispatchEvent(new Event('pagehide')); });
    const saved = JSON.parse(localStorage.getItem('bionodulo-ai-sessions.cloud.user-a.team-a')!);
    expect(saved[0].turns[1].steps[0].proposedFor).toEqual({ id: 'own-a', name: 'Workflow A' });
  });

  it('records the workflow a proposal is made for and offers Apply on that workflow only', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    vi.mocked(apiPost).mockResolvedValueOnce({
      steps: [{ type: 'propose_changes', content: '', workflow: { nodes: [{ id: 'trim', type: 'fastp', x: 0, y: 0 }], edges: [] } }],
    });
    const apply = vi.fn();
    const modal = (wf: Workflow) => <AIWorkflowModal workflow={wf} onClose={() => undefined} onApplyWorkflow={apply} />;
    const view = render(modal(workflow({ id: 'own-a', name: 'Workflow A' })));
    fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), { target: { value: 'Add trimming' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    await screen.findByRole('button', { name: 'Apply Changes' });

    view.rerender(modal(workflow({ id: 'own-b', name: 'Workflow B' })));
    expect(screen.queryByRole('button', { name: 'Apply Changes' })).not.toBeInTheDocument();
    expect(screen.getByRole('note')).toHaveTextContent('Made for "Workflow A", which is not open. Open it to apply this proposal.');

    view.rerender(modal(workflow({ id: 'own-a', name: 'Workflow A' })));
    fireEvent.click(screen.getByRole('button', { name: 'Apply Changes' }));
    expect(apply).toHaveBeenCalledTimes(1);
    expect(apply).toHaveBeenCalledWith(
      expect.objectContaining({ id: 'own-a', nodes: [expect.objectContaining({ id: 'trim' })] }), expect.objectContaining({ name: 'Workflow A' }),
    );
  });

  it('hands Apply the workflow the proposal was made from, also when the open workflow has changed since', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const nodes: Workflow['nodes'] = [
      { id: 'a', type: 'fastqc', position: [0, 0], params: { x: 1 }, node_info: { display_name: 'FastQC' } as Workflow['nodes'][number]['node_info'] },
      { id: 'b', type: 'multiqc', position: [0, 200], params: {} },
    ];
    const edges: Workflow['edges'] = [{ id: 'e1', from: { node: 'a', output: 'out' }, to: { node: 'b', input: 'in' } }];
    const parameters = [{ name: 'threads', type: 'INT', value: 4 }];
    vi.mocked(apiPost).mockResolvedValueOnce({
      steps: [{ type: 'propose_changes', content: '', workflow: { name: 'Shared', nodes: [{ ...nodes[0], params: { x: 9 } }, nodes[1]], edges } }],
    });
    const apply = vi.fn();
    const modal = (wf: Workflow) => <AIWorkflowModal workflow={wf} onClose={() => undefined} onApplyWorkflow={apply} />;
    const sent = { ...workflow({ id: 'own-a', name: 'Shared', nodes, edges }), parameters };
    const view = render(modal(sent));
    fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), { target: { value: 'Set x' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    await screen.findByRole('button', { name: 'Apply Changes' });
    view.rerender(modal({ ...sent, nodes: [...nodes, { id: 'later', type: 'fastqc', position: [9, 9], params: {} }] }));
    fireEvent.click(screen.getByRole('button', { name: 'Apply Changes' }));

    expect(apply).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ nodes: [expect.objectContaining({ id: 'a', params: { x: 9 } }), expect.objectContaining({ id: 'b' })] }),
      {
        name: 'Shared', edges, parameters, comments: undefined,
        // Without the catalogue entries: nothing compares them.
        nodes: [{ id: 'a', type: 'fastqc', position: [0, 0], params: { x: 1 } }, nodes[1]],
      },
    );
  });

  it('says that a proposal was applied only once it was, and asks one thing at a time', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    localStorage.setItem('bionodulo-ai-sessions', JSON.stringify([{
      id: 'session-1', name: 'Earlier proposal', createdAt: Date.now(), turns: [{
        role: 'assistant', steps: [{ type: 'propose_changes', content: '', workflow: workflow({ name: 'Earlier draft' }) }],
      }],
    }]));
    const answers: Array<(applied: boolean) => void> = [];
    const apply = vi.fn(() => new Promise<boolean>(resolve => { answers.push(resolve); }));
    render(<AIWorkflowModal workflow={workflow()} onClose={() => undefined} onApplyWorkflow={apply} />);
    const button = screen.getByRole('button', { name: 'Apply Changes' });
    const applied = 'Workflow applied successfully! Let me know if you need any adjustments.';

    // A shared session asked first, and the person closed the question.
    fireEvent.click(button);
    fireEvent.click(button);
    expect(apply).toHaveBeenCalledTimes(1);
    await act(async () => { answers[0](false); });
    expect(screen.queryByText(applied)).not.toBeInTheDocument();

    fireEvent.click(button);
    expect(apply).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(applied)).not.toBeInTheDocument();
    await act(async () => { answers[1](true); });
    expect(screen.getByText(applied)).toBeInTheDocument();
  });

  it('saves what a proposal was made from with it, and drops only that when it is too large', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const proposal = { type: 'propose_changes', content: '', description: 'Trims the reads', workflow: { nodes: [{ id: 'trim', type: 'fastp', position: [0, 0], params: {} }], edges: [] } };
    const savedSteps = async (text: string) => {
      localStorage.clear();
      vi.mocked(apiPost).mockResolvedValueOnce({ steps: [proposal] });
      const nodes: Workflow['nodes'] = [{ id: 'note', type: 'note', position: [0, 0], params: { text } }];
      const view = render(<AIWorkflowModal workflow={workflow({ id: 'own-a', name: 'Shared', nodes })} onClose={() => undefined} onApplyWorkflow={() => undefined} />);
      fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), { target: { value: 'Add trimming' } });
      fireEvent.click(screen.getByRole('button', { name: 'Send' }));
      await screen.findByRole('button', { name: 'Apply Changes' });
      await act(async () => { window.dispatchEvent(new Event('pagehide')); });
      view.unmount();
      const sessions = JSON.parse(localStorage.getItem('bionodulo-ai-sessions')!) as Array<{ turns: Array<{ steps?: Array<Record<string, unknown>> }> }>;
      return sessions[0].turns.at(-1)!.steps!.filter(step => step.type === 'propose_changes');
    };
    const [small] = await savedSteps('short');
    expect(small.madeFrom).toMatchObject({ name: 'Shared', nodes: [{ id: 'note', params: { text: 'short' } }] });
    const [large] = await savedSteps('x'.repeat(20_001));
    expect(large.madeFrom).toBeUndefined();
    expect(large.workflow).toMatchObject({ nodes: [{ id: 'trim' }] });
  });

  it('renders shell and session chrome from the active locale', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <AIWorkflowModal
        workflow={workflow()}
        onClose={() => undefined}
        onApplyWorkflow={() => undefined}
      />,
    );

    expect(screen.getByText('Asistente de flujos de trabajo con IA')).toBeInTheDocument();
    expect(screen.getByText('¡Hola! Puedo ayudarte a crear flujos de trabajo de bioinformática. ¿En qué tipo de análisis estás trabajando?')).toBeInTheDocument();
    expect(screen.queryByText('Asistente de workflows con IA')).not.toBeInTheDocument();
    expect(screen.queryByText(/crear workflows de bioinformática/i)).not.toBeInTheDocument();
    expect(screen.getByTitle('Sesiones')).toBeInTheDocument();
    expect(screen.getByTitle('Cerrar')).toBeInTheDocument();

    fireEvent.click(screen.getByTitle('Sesiones'));

    expect(screen.getByText('Sesiones de chat')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Nuevo/ })).toBeInTheDocument();
    expect(screen.getByText('Nuevo chat')).toBeInTheDocument();
    expect(screen.getByText('1 mensaje')).toBeInTheDocument();
    expect(screen.getByTitle('Cambiar nombre')).toBeInTheDocument();
    expect(screen.getByTitle('Eliminar')).toBeInTheDocument();
  });

  it('lists the sessions in a menu: arrow keys reach its rows, Escape closes it, and a rename is asked for in a dialog', async () => {
    const { setLanguage } = await import('../i18n'); await setLanguage('en');
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const { ConfirmDialogHost } = await import('../components/ui');
    const view = render(<>
      <ConfirmDialogHost />
      <AIWorkflowModal workflow={workflow()} onClose={() => undefined} onApplyWorkflow={() => undefined} />
    </>);
    const sessions = screen.getByTitle('Sessions');
    expect(sessions).toHaveAttribute('aria-haspopup', 'menu');
    fireEvent.click(sessions);

    // The shared menu: drawn over the page, not inside the drawer.
    const menu = screen.getByRole('menu', { name: 'Chat Sessions' });
    expect(view.container.contains(menu)).toBe(false);
    expect(sessions).toHaveAttribute('aria-expanded', 'true');
    const create = within(menu).getByRole('button', { name: /New/ });
    const open = within(menu).getByRole('menuitemradio', { name: /New Chat/ });
    expect(open).toHaveAttribute('aria-checked', 'true');
    expect(create).toHaveFocus();
    fireEvent.keyDown(create, { key: 'ArrowDown' });
    expect(open).toHaveFocus();
    fireEvent.keyDown(open, { key: 'ArrowDown' });
    expect(within(menu).getByTitle('Rename')).toHaveFocus();

    fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(sessions).toHaveFocus();

    // A press outside closes it too.
    fireEvent.click(sessions);
    fireEvent.mouseDown(screen.getByPlaceholderText('Ask about workflows...'));
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();

    fireEvent.click(sessions);
    fireEvent.click(within(screen.getByRole('menu')).getByTitle('Rename'));
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    const prompt = await screen.findByRole('dialog', { name: 'Rename' });
    fireEvent.change(within(prompt).getByRole('textbox'), { target: { value: 'Variant calling' } });
    await act(async () => { fireEvent.click(within(prompt).getByRole('button', { name: 'Rename' })); await Promise.resolve(); });

    fireEvent.click(sessions);
    expect(within(screen.getByRole('menu')).getByRole('menuitemradio', { name: /Variant calling/ })).toBeInTheDocument();
  });

  it('keeps the replacement session active after deleting the last chat', async () => {
    await import('../i18n');
    vi.mocked(streamAIChat).mockImplementationOnce(async (_request, onStep) => {
      onStep({ type: 'reply', content: 'New session reply' });
    });
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    render(<AIWorkflowModal workflow={workflow()} onClose={() => undefined} onApplyWorkflow={() => undefined} />);
    fireEvent.click(screen.getByTitle('Sessions'));
    fireEvent.click(screen.getByTitle('Delete'));
    fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), {
      target: { value: 'Hello replacement' },
    });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Send' })); });
    expect(screen.getByText('Hello replacement')).toBeInTheDocument();
    expect(screen.getByText('New session reply')).toBeInTheDocument();
  });

  it('renders quick prompts and input controls from the active locale', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <AIWorkflowModal
        workflow={workflow()}
        onClose={() => undefined}
        onApplyWorkflow={() => undefined}
      />,
    );

    expect(screen.getByRole('button', { name: 'Resumir mi flujo de trabajo' })).toHaveAttribute(
      'title',
      'Usa get_workflow_summary y dime que hace mi flujo de trabajo actual en 3-4 frases.',
    );
    expect(screen.getByRole('button', { name: '¿Qué falló?' })).toHaveAttribute(
      'title',
      'Usa explain_last_failure y dime por qué falló la ejecución más reciente y cómo solucionarlo.',
    );
    expect(screen.getByRole('button', { name: 'Buscar QC faltante' })).toHaveAttribute(
      'title',
      'Revisa mi flujo de trabajo y sugiere pasos de control de calidad que podrían faltar.',
    );
    expect(screen.getByRole('button', { name: 'Sugerir siguiente paso' })).toHaveAttribute(
      'title',
      'Según el flujo de trabajo actual, ¿qué siguiente paso de análisis debería añadir?',
    );
    expect(screen.getByTitle('Adjuntar un archivo o pegar una imagen')).toBeInTheDocument();
    expect(screen.getByPlaceholderText('Pregunta sobre flujos...')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Enviar' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Resumir mi workflow' })).not.toBeInTheDocument();
    expect(screen.queryByPlaceholderText('Pregunta sobre workflows... (pega imagenes directamente)')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Resumir mi flujo de trabajo' }));

    expect(screen.getByDisplayValue('Usa get_workflow_summary y dime que hace mi flujo de trabajo actual en 3-4 frases.')).toBeInTheDocument();
    expect(screen.queryByDisplayValue('Usa get_workflow_summary y dime que hace mi workflow actual en 3-4 frases.')).not.toBeInTheDocument();
  });

  it('renders assistant step controls from the active locale', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const { setLanguage } = await import('../i18n');
    const onApplyWorkflow = vi.fn();

    await setLanguage('es');
    localStorage.setItem('bionodulo-ai-sessions', JSON.stringify([{
      id: 'session-1',
      name: 'Run help',
      createdAt: Date.now(),
      turns: [{
        role: 'assistant',
        model: 'test-model',
        steps: [
          { type: 'thinking', content: 'Reasoning text' },
          { type: 'tool_result', name: 'get_workflow_summary', content: '', result: { ok: true } },
          { type: 'propose_changes', content: '', workflow: workflow({ name: 'Suggested' }) },
        ],
      }],
    }]));

    render(
      <AIWorkflowModal
        workflow={workflow()}
        onClose={() => undefined}
        onApplyWorkflow={onApplyWorkflow}
      />,
    );

    expect(screen.queryByText('Reasoning text')).not.toBeInTheDocument();
    const line = screen.getByRole('button', { name: 'Usó 1 herramienta' });
    expect(line).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(line);
    expect(screen.getByText('Razonamiento')).toBeInTheDocument();
    expect(screen.getByText('Reasoning text')).toBeInTheDocument();
    expect(screen.getByText('test-model')).toBeInTheDocument();
    const row = screen.getByRole('button', { name: /^Get workflow summary/ });
    expect(row).toHaveTextContent('Completado');
    fireEvent.click(row);
    expect(screen.getByText('Respuesta')).toBeInTheDocument();
    expect(screen.getByText('Cambios propuestos')).toBeInTheDocument();
    expect(screen.getByText('La IA sugiere modificar el flujo de trabajo.')).toBeInTheDocument();
    expect(screen.queryByText('La IA sugiere modificar el workflow.')).not.toBeInTheDocument();
    const applyButton = screen.getByRole('button', { name: 'Aplicar cambios' });
    expect(applyButton).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Copiar al lienzo/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Previsualizar JSON' })).toBeInTheDocument();

    fireEvent.click(applyButton);

    expect(onApplyWorkflow).toHaveBeenCalledWith(expect.objectContaining({ name: 'Suggested' }), undefined);
    expect(await screen.findByText('Flujo de trabajo aplicado correctamente. Dime si necesitas algún ajuste.')).toBeInTheDocument();
    expect(screen.queryByText('Workflow aplicado correctamente. Dime si necesitas algun ajuste.')).not.toBeInTheDocument();
  });

  it('applies current workflow metadata when proposed workflow omits workflow data', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const onApplyWorkflow = vi.fn();
    const activeWorkflow = workflow({
      id: 'wf-active',
      version: '2.5',
      app: 'BioNodulo',
      name: 'RNA QC Pipeline',
      description: 'Current tab description',
      nodes: [{ id: 'existing-node', type: 'fastqc', x: 0, y: 0 }],
      edges: [],
    });

    vi.mocked(apiPost).mockResolvedValueOnce({
      model: 'test-model',
      steps: [{
        type: 'propose_changes',
        content: '',
        workflow: {
          nodes: [{ id: 'new-node', type: 'multiqc', x: 10, y: 10 }],
          edges: [],
        },
      }],
    });

    render(
      <AIWorkflowModal
        workflow={activeWorkflow}
        onClose={() => undefined}
        onApplyWorkflow={onApplyWorkflow}
      />,
    );

    fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), {
      target: { value: 'Add MultiQC' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Apply Changes' }));

    expect(onApplyWorkflow).toHaveBeenCalledWith(expect.objectContaining({
      id: 'wf-active',
      version: '2.5',
      app: 'BioNodulo',
      name: 'RNA QC Pipeline',
      description: 'Current tab description',
      nodes: [expect.objectContaining({ id: 'new-node', type: 'multiqc' })],
      edges: [],
    }), expect.anything());
    expect(onApplyWorkflow).not.toHaveBeenCalledWith(expect.objectContaining({ name: 'Untitled' }), expect.anything());
  });

  it('applies the active locale untitled fallback when no workflow name is available', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const { setLanguage } = await import('../i18n');
    const onApplyWorkflow = vi.fn();

    await setLanguage('es');
    vi.mocked(apiPost).mockResolvedValueOnce({
      model: 'test-model',
      steps: [{
        type: 'propose_changes',
        content: '',
        workflow: {
          nodes: [],
          edges: [],
        },
      }],
    });

    render(
      <AIWorkflowModal
        workflow={workflow({ name: '' })}
        onClose={() => undefined}
        onApplyWorkflow={onApplyWorkflow}
      />,
    );

    fireEvent.change(screen.getByPlaceholderText('Pregunta sobre flujos...'), {
      target: { value: 'Crear workflow sin nombre' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Enviar' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Aplicar cambios' }));

    expect(onApplyWorkflow).toHaveBeenCalledWith(expect.objectContaining({ name: 'Sin título' }), expect.anything());
    expect(onApplyWorkflow).not.toHaveBeenCalledWith(expect.objectContaining({ name: 'Untitled' }), expect.anything());
  });

  it('keeps explicit proposed workflow metadata from the AI response', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const onApplyWorkflow = vi.fn();

    vi.mocked(apiPost).mockResolvedValueOnce({
      model: 'test-model',
      steps: [{
        type: 'propose_changes',
        content: '',
        workflow: {
          id: 'wf-proposed',
          version: '3.0',
          app: 'External Builder',
          name: 'AI Renamed Workflow',
          description: 'AI generated metadata',
          nodes: [],
          edges: [],
        },
      }],
    });

    render(
      <AIWorkflowModal
        workflow={workflow({ id: 'wf-active', name: 'RNA QC Pipeline' })}
        onClose={() => undefined}
        onApplyWorkflow={onApplyWorkflow}
      />,
    );

    fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), {
      target: { value: 'Rename it' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Apply Changes' }));

    expect(onApplyWorkflow).toHaveBeenCalledWith(expect.objectContaining({
      id: 'wf-proposed',
      version: '3.0',
      app: 'External Builder',
      name: 'AI Renamed Workflow',
      description: 'AI generated metadata',
    }), expect.anything());
  });

  it('renders sending controls from the active locale', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <AIWorkflowModal
        workflow={workflow()}
        onClose={() => undefined}
        onApplyWorkflow={() => undefined}
      />,
    );

    fireEvent.change(screen.getByPlaceholderText('Pregunta sobre flujos...'), {
      target: { value: 'Ayudame con QC' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Enviar' }));

    expect(await screen.findByText('Solicitud en cola')).toBeInTheDocument();
    expect(screen.getAllByTitle('Detener generación')).toHaveLength(2);
    expect(screen.getAllByRole('button', { name: /Detener/ })).toHaveLength(2);
  });

  it('starts the seconds of a new answer at zero after an idle modal', async () => {
    await import('../i18n');
    let clock = 1_000;
    const dateNow = vi.spyOn(Date, 'now').mockImplementation(() => clock);
    try {
      const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
      render(<AIWorkflowModal workflow={workflow()} onClose={() => undefined} onApplyWorkflow={() => undefined} />);
      clock = 97_000;
      fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), {
        target: { value: 'Check progress' },
      });
      fireEvent.click(screen.getByRole('button', { name: 'Send' }));
      expect(screen.getByText('0 s')).toBeInTheDocument();
      expect(screen.queryByText(/-\d+ s/)).not.toBeInTheDocument();
    } finally {
      dateNow.mockRestore();
    }
  });

  it('shows chronological tool activity and replaces a draft with the final reply', async () => {
    await import('../i18n');
    vi.mocked(streamAIChat).mockImplementationOnce(async (_request, onStep) => {
      onStep({ type: 'status', content: 'Waiting for model', status: 'running' });
      onStep({ type: 'tool_call', content: '', name: 'scan', id: 'tool-1', arguments: { file: 'x' }, status: 'running' });
      onStep({ type: 'tool_result', content: '', name: 'scan', id: 'tool-1', result: { ok: true }, status: 'completed', duration_ms: 1200 });
      onStep({ type: 'reply_delta', content: 'Part' });
      onStep({ type: 'reply_delta', content: 'ial' });
      onStep({ type: 'reply', content: 'Final response' });
    });
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    render(<AIWorkflowModal workflow={workflow()} onClose={() => undefined} onApplyWorkflow={() => undefined} />);
    fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), { target: { value: 'scan' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Send' })); });
    expect(await screen.findByText('Final response')).toBeInTheDocument();
    expect(screen.queryByText('Model response received')).not.toBeInTheDocument();
    expect(screen.queryByText('Scan')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /^Used 1 tool/ }));
    expect(screen.getByText('Model response received')).toBeInTheDocument();
    // The call and its answer are one row, with its state and time.
    expect(screen.getByRole('button', { name: /^Scan/ })).toHaveTextContent('ScanCompleted1.2 s');
    expect(screen.queryByText('Partial')).not.toBeInTheDocument();
  });

  it('shows what a tool answered and a proposal as JSON without the keys typed into a step', async () => {
    await import('../i18n');
    const nodes = [{ id: 'ask', type: 'llm_prompt', params: { api_key: 'sk-live-0123456789', prompt: 'Name the gene' } }];
    vi.mocked(streamAIChat).mockImplementationOnce(async (_request, onStep) => {
      onStep({ type: 'tool_call', content: '', name: 'get_workflow', id: 'tool-1', arguments: {}, status: 'running' });
      onStep({ type: 'tool_result', content: '', name: 'get_workflow', id: 'tool-1', result: { nodes }, status: 'completed', duration_ms: 5 });
      onStep({ type: 'propose_changes', content: '', workflow: { nodes, edges: [] } });
    });
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    render(<AIWorkflowModal workflow={workflow()} onClose={() => undefined} onApplyWorkflow={() => undefined} />);
    fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), { target: { value: 'read it' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Send' })); });
    fireEvent.click(await screen.findByRole('button', { name: /^Used 1 tool/ }));
    fireEvent.click(screen.getByRole('button', { name: /^Get workflow/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Preview JSON' }));
    // The proposal, what the tool was given and what it answered.
    const blocks = Array.from(document.querySelectorAll('.ai-step-pre')).map(element => element.textContent ?? '');
    expect(blocks).toHaveLength(3);
    const shown = blocks.filter(text => text !== '{}');
    expect(shown).toHaveLength(2);
    for (const text of shown) {
      expect(text).toContain('"api_key": "***"');
      expect(text).toContain('Name the gene');
    }
    expect(document.body.innerHTML).not.toContain('sk-live-0123456789');
  });

  it('replaces streamed tool planning text with its matching commentary event', async () => {
    await import('../i18n');
    vi.mocked(streamAIChat).mockImplementationOnce(async (_request, onStep) => {
      onStep({ type: 'reply_delta', content: 'Checking nodes', id: 'model-1' });
      onStep({ type: 'commentary', content: 'Checking nodes', id: 'model-1' });
      onStep({ type: 'reply', content: 'Done', id: 'model-2' });
    });
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    render(<AIWorkflowModal workflow={workflow()} onClose={() => undefined} onApplyWorkflow={() => undefined} />);
    fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), { target: { value: 'check' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Send' })); });
    expect(screen.queryByText('Checking nodes')).not.toBeInTheDocument();
    expect(screen.getByText('Done')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /^Details/ }));
    expect(screen.getAllByText('Checking nodes')).toHaveLength(1);
  });

  it('waits for the proposal stream to settle before allowing Apply', async () => {
    await import('../i18n');
    let release!: () => void;
    vi.mocked(streamAIChat).mockImplementationOnce(async (_request, onStep) => {
      onStep({ type: 'propose_changes', content: '', workflow: { nodes: [], edges: [] } });
      await new Promise<void>(resolve => { release = resolve; });
      onStep({ type: 'reply', content: 'Final answer' });
    });
    const onApplyWorkflow = vi.fn();
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    render(<AIWorkflowModal workflow={workflow()} onClose={() => undefined} onApplyWorkflow={onApplyWorkflow} />);
    fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), {
      target: { value: 'Change workflow' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    const applyButton = await screen.findByRole('button', { name: 'Apply Changes' });
    expect(applyButton).toBeDisabled();
    fireEvent.click(applyButton);
    expect(onApplyWorkflow).not.toHaveBeenCalled();
    await act(async () => { release(); });
    expect(applyButton).toBeEnabled();
    fireEvent.click(applyButton);
    expect(onApplyWorkflow).toHaveBeenCalledTimes(1);
    expect(screen.getByText('Final answer')).toBeInTheDocument();
  });

  it('keeps older proposal actions disabled during a newer stream', async () => {
    await import('../i18n');
    localStorage.setItem('bionodulo-ai-sessions', JSON.stringify([{
      id: 'session-1', name: 'Earlier proposal', createdAt: Date.now(), turns: [{
        role: 'assistant', steps: [{ type: 'propose_changes', content: '', workflow: workflow({ name: 'Earlier draft' }) }],
      }],
    }]));
    let release!: () => void;
    vi.mocked(streamAIChat).mockImplementationOnce(async (_request, onStep) => {
      await new Promise<void>(resolve => { release = resolve; });
      onStep({ type: 'reply', content: 'Newer final answer' });
    });
    const onApplyWorkflow = vi.fn();
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    render(<AIWorkflowModal workflow={workflow()} onClose={() => undefined} onApplyWorkflow={onApplyWorkflow} />);
    const applyButton = screen.getByRole('button', { name: 'Apply Changes' });
    expect(applyButton).toBeEnabled();
    fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), {
      target: { value: 'A newer question' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(applyButton).toBeDisabled();
    fireEvent.click(applyButton);
    expect(onApplyWorkflow).not.toHaveBeenCalled();
    await act(async () => { release(); });
    expect(screen.getByText('Newer final answer')).toBeInTheDocument();
    expect(applyButton).toBeEnabled();
    fireEvent.click(applyButton);
    expect(onApplyWorkflow).toHaveBeenCalledTimes(1);
    expect(screen.getByText('Newer final answer')).toBeInTheDocument();
  });

  it('renders stopped assistant note from the active locale', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <AIWorkflowModal
        workflow={workflow()}
        onClose={() => undefined}
        onApplyWorkflow={() => undefined}
      />,
    );

    fireEvent.change(screen.getByPlaceholderText('Pregunta sobre flujos...'), {
      target: { value: 'Ayudame con QC' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Enviar' }));

    const stopButtons = await screen.findAllByRole('button', { name: /Detener/ });
    fireEvent.click(stopButtons[0]);

    expect(await screen.findByText('Generación detenida por el usuario.')).toBeInTheDocument();
  });

  it('renders regenerate controls from the active locale', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');
    localStorage.setItem('bionodulo-ai-sessions', JSON.stringify([{
      id: 'session-1',
      name: 'Run help',
      createdAt: Date.now(),
      turns: [
        { role: 'user', content: 'Revisa mi workflow' },
        { role: 'assistant', content: 'Respuesta previa' },
      ],
    }]));

    render(
      <AIWorkflowModal
        workflow={workflow()}
        onClose={() => undefined}
        onApplyWorkflow={() => undefined}
      />,
    );

    expect(screen.getByRole('button', { name: /Regenerar/ })).toHaveAttribute(
      'title',
      'Volver a ejecutar la pregunta anterior',
    );
  });

  it('renders pasted canvas node prompt from the active locale', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <AIWorkflowModal
        workflow={workflow()}
        onClose={() => undefined}
        onApplyWorkflow={() => undefined}
      />,
    );

    fireEvent.paste(screen.getByPlaceholderText('Pregunta sobre flujos...'), {
      clipboardData: {
        getData: (type: string) =>
          type === 'text'
            ? 'bionodulo_clipboard:{"nodes":[{"type":"fastqc"},{"type":"multiqc"}],"edges":[{"from":"a","to":"b"}]}'
            : '',
        items: [],
      },
    });

    expect(await screen.findByDisplayValue('Aquí están mis nodos seleccionados (2 nodos, 1 arista): fastqc, multiqc')).toBeInTheDocument();
  });

  it('renders an honest error turn (never canned text) when the backend fails', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');
    const chatError = new Error('offline');
    vi.mocked(apiPost).mockRejectedValueOnce(chatError);

    render(
      <AIWorkflowModal
        workflow={workflow()}
        onClose={() => undefined}
        onApplyWorkflow={() => undefined}
      />,
    );

    fireEvent.change(screen.getByPlaceholderText('Pregunta sobre flujos...'), {
      target: { value: 'rna workflow' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Enviar' }));

    expect(await screen.findByText('La solicitud al asistente falló: offline')).toBeInTheDocument();
    expect(screen.getByText('Revisa tu conexión o inicia sesión, luego inténtalo de nuevo.')).toBeInTheDocument();
    expect(loggingMock.logError).toHaveBeenCalledWith('aiWorkflow.chat', chatError);
    // The canned local responses must never mask a backend failure.
    expect(screen.queryByText(/Para RNA-Seq, recomiendo/)).not.toBeInTheDocument();
  });

  it('shows the server detail and retry action for an API failure', async () => {
    await import('../i18n');
    vi.mocked(apiPost).mockRejectedValueOnce(new ApiError('HTTP 429', 429, 'Too Many Requests', { error: 'Daily assistant quota reached' }));
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    render(<AIWorkflowModal workflow={workflow()} onClose={() => undefined} onApplyWorkflow={() => undefined} />);
    fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), { target: { value: 'help' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(await screen.findByText('The assistant request failed: Daily assistant quota reached')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Retry/ })).toBeInTheDocument();
  });

  it('labels a cancelled tool separately from a failed tool', async () => {
    await import('../i18n');
    localStorage.setItem('bionodulo-ai-sessions', JSON.stringify([{
      id: 'session-1', name: 'Run help', createdAt: Date.now(), turns: [{ role: 'assistant', steps: [
        { type: 'tool_call', content: '', name: 'scan', id: 'c1', status: 'running' },
        { type: 'tool_result', content: '', name: 'scan', id: 'c1', status: 'error', result: { result: { status: 'cancelled' } } },
      ] }],
    }]));
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    render(<AIWorkflowModal workflow={workflow()} onClose={() => undefined} onApplyWorkflow={() => undefined} />);
    // A cancelled tool is not counted as failed.
    fireEvent.click(screen.getByRole('button', { name: 'Used 1 tool' }));
    expect(screen.getByText('Cancelled')).toBeInTheDocument();
    expect(screen.queryByText('Failed')).not.toBeInTheDocument();
  });

  it('makes the runs the assistant queued this person\'s, and no run of a failed or other tool', async () => {
    await import('../i18n');
    const { isOwnRunId, ownRunIdsAtom } = await import('../features/runs/runOwnership');
    const { runFeedback } = await import('../features/runFeedback/runFeedback');
    onTestFinished(() => { getDefaultStore().set(ownRunIdsAtom, new Set<string>()); runFeedback.reset(); });
    vi.mocked(streamAIChat).mockImplementationOnce(async (_request, onStep) => {
      onStep({ type: 'tool_result', content: '', name: 'run_workflow', id: 'c1', status: 'completed',
        result: { status: 'ok', result: { run_id: 'assistant-run', status: 'queued' } } });
      onStep({ type: 'tool_result', content: '', name: 'retry_run', id: 'c2', status: 'completed',
        result: { status: 'ok', result: { retried_from: 'old', run_id: 'assistant-retry' } } });
      onStep({ type: 'tool_result', content: '', name: 'run_workflow', id: 'c3', status: 'error',
        result: { status: 'error', error: 'refused', result: { run_id: 'refused-run' } } });
      onStep({ type: 'tool_result', content: '', name: 'get_run_status', id: 'c4', status: 'completed',
        result: { status: 'ok', result: { run_id: 'someone-elses' } } });
      onStep({ type: 'reply', content: 'Queued.' });
    });
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    render(<AIWorkflowModal workflow={workflow({ id: 'wf-open', name: 'RNA-seq QC' })} onClose={() => undefined} onApplyWorkflow={() => undefined} />);
    fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), { target: { value: 'Run it' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Send' })); });

    expect(isOwnRunId('assistant-run')).toBe(true);
    expect(isOwnRunId('assistant-retry')).toBe(true);
    expect(runFeedback.phaseOf('assistant-run')).toBe('queued');
    expect(isOwnRunId('refused-run')).toBe(false);
    expect(isOwnRunId('someone-elses')).toBe(false);
  });

  it('logs unexpected chat failures and renders them as error turns too', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const thrownValue = 'unexpected-chat-failure';

    vi.mocked(apiPost).mockRejectedValueOnce(thrownValue);

    render(
      <AIWorkflowModal
        workflow={workflow()}
        onClose={() => undefined}
        onApplyWorkflow={() => undefined}
      />,
    );

    fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), {
      target: { value: 'rna workflow' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));

    expect(await screen.findByText('The assistant request failed: unexpected-chat-failure')).toBeInTheDocument();
    expect(screen.getByText('Check your connection or sign-in status, then try again.')).toBeInTheDocument();
    expect(loggingMock.logError).toHaveBeenCalledWith('aiWorkflow.chat', thrownValue);
    expect(screen.queryByText(/For RNA-Seq, I recommend/)).not.toBeInTheDocument();
  });

  it('suggests skills for slash commands and inserts the selection without sending', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');

    // Call history accumulates across tests in this file — reset so the
    // "did not send" assertion below only covers this test.
    vi.mocked(apiPost).mockClear();
    vi.mocked(apiGet).mockResolvedValue({
      skills: [
        { name: 'qc-report', description: 'Aggregate QC metrics', source: 'user' },
        { name: 'rnaseq', description: 'RNA-seq pipeline helper', source: 'bundled' },
      ],
    });

    render(
      <AIWorkflowModal
        workflow={workflow()}
        onClose={() => undefined}
        onApplyWorkflow={() => undefined}
      />,
    );

    const chatInput = screen.getByPlaceholderText('Ask about workflows...');
    fireEvent.change(chatInput, { target: { value: '/' } });

    // Both skills listed once the fetch resolves.
    expect(await screen.findByText('/rnaseq')).toBeInTheDocument();
    expect(screen.getByText('/qc-report')).toBeInTheDocument();
    expect(screen.getByRole('listbox')).toBeInTheDocument();

    // Prefix filtering narrows the list.
    fireEvent.change(chatInput, { target: { value: '/rn' } });
    expect(screen.getByText('/rnaseq')).toBeInTheDocument();
    expect(screen.queryByText('/qc-report')).not.toBeInTheDocument();

    // Enter inserts the command; it does NOT send the message.
    fireEvent.keyDown(chatInput, { key: 'Enter' });
    expect(chatInput).toHaveValue('/rnaseq ');
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
    expect(apiPost).not.toHaveBeenCalled();

    // Typing a normal message hides the dropdown for good.
    fireEvent.change(chatInput, { target: { value: 'hello' } });
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
  });

  it('omits model metadata when the stream does not supply it', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');
    vi.mocked(apiPost).mockResolvedValueOnce({
      steps: [{ type: 'reply', content: 'Listo' }],
    });

    render(
      <AIWorkflowModal
        workflow={workflow()}
        onClose={() => undefined}
        onApplyWorkflow={() => undefined}
      />,
    );

    fireEvent.change(screen.getByPlaceholderText('Pregunta sobre flujos...'), {
      target: { value: 'Ayudame con QC' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Enviar' }));

    expect(await screen.findByText('Listo')).toBeInTheDocument();
    expect(screen.queryByText('Modelo desconocido')).not.toBeInTheDocument();
  });
});

describe('the model of private AI', () => {
  const MODELS = [
    { id: 'bionodulo-private-swift', name: 'Swift 2', maker: 'Maker', creditsPerAnswer: 20 },
    { id: 'bionodulo-private-deep', name: 'Deep 3.1', maker: 'Other Maker', creditsPerAnswer: 1 },
  ];
  const store = getDefaultStore();
  const offer = (assistant: AssistantService | null | undefined) =>
    store.set(cloudAccountAtom, { plan: 'team', credits: { remaining: 1, total: 1 }, assistant });
  const privately = (models = MODELS) => offer({ private: true, models });
  const button = () => screen.queryByTitle(/^(Choose the model|Elegir el modelo)$/);
  const asked = () => vi.mocked(streamAIChat).mock.calls.at(-1)![0] as Record<string, unknown>;

  async function open(config: CloudConfig = cloudConfig('team-a')) {
    store.set(cloudConfigAtom, config);
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    return render(<AIWorkflowModal workflow={workflow()} onClose={() => undefined} onApplyWorkflow={() => undefined} />);
  }
  async function ask(...steps: Array<{ type: string; content: string }>) {
    vi.mocked(apiPost).mockResolvedValueOnce({ steps });
    fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), { target: { value: 'Help' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Send' })); await Promise.resolve(); });
  }

  beforeEach(async () => {
    const { setLanguage } = await import('../i18n'); await setLanguage('en');
    localStorage.clear();
    setSetting('bionodulo.ai.assistantModel', '');
    Element.prototype.scrollIntoView = vi.fn();
    vi.mocked(streamAIChat).mockClear();
    store.set(cloudInviteSessionAtom, null);
  });
  afterEach(() => { store.set(cloudAccountAtom, null); });

  it('is the first of the website\'s list, in a menu with what an answer of each costs', async () => {
    privately();
    await open();
    expect(button()).toHaveTextContent(/^Swift 2$/);
    fireEvent.click(button()!);
    const menu = screen.getByRole('menu', { name: 'Choose the model' });
    expect(within(menu).getAllByRole('menuitemradio').map(row => row.textContent)).toEqual([
      'Swift 2 Maker about 20 credits an answer', 'Deep 3.1 Other Maker about 1 credit an answer',
    ]);
    expect(within(menu).getByRole('menuitemradio', { checked: true })).toHaveTextContent('Swift 2');
    expect(menu).toHaveTextContent('Private AI. Nothing you send is stored.');
  });

  it('is asked for once chosen, and remembered', async () => {
    privately();
    const first = await open();
    await ask({ type: 'reply', content: 'Done' });
    expect(asked()).toMatchObject({ assistant_model: 'bionodulo-private-swift', team_id: 'team-a' });

    fireEvent.click(button()!);
    fireEvent.click(screen.getByRole('menuitemradio', { name: /^Deep 3\.1/ }));
    expect(screen.queryByRole('menu')).toBeNull();
    expect(button()).toHaveFocus();
    expect(button()).toHaveTextContent('Deep 3.1');
    first.unmount();

    await open();
    expect(button()).toHaveTextContent('Deep 3.1');
    await ask({ type: 'reply', content: 'Done' });
    expect(asked()).toMatchObject({ assistant_model: 'bionodulo-private-deep' });
  });

  it('falls back to the first when the website no longer lists the remembered one', async () => {
    setSetting('bionodulo.ai.assistantModel', 'bionodulo-private-deep');
    privately([MODELS[0]]);
    await open();
    expect(button()).toHaveTextContent('Swift 2');
    await ask({ type: 'reply', content: 'Done' });
    expect(asked()).toMatchObject({ assistant_model: 'bionodulo-private-swift' });
  });

  it('keeps the order of the list, and names a maker only where the name does not', async () => {
    const models = [MODELS[1], { ...MODELS[0], name: 'maker Swift 2' }];
    privately(models);
    await open();
    expect(button()).toHaveTextContent(/^Deep 3\.1$/);
    fireEvent.click(button()!);
    expect(screen.getAllByRole('menuitemradio').map(row => row.textContent)).toEqual([
      'Deep 3.1 Other Maker about 1 credit an answer', 'maker Swift 2 about 20 credits an answer',
    ]);
  });

  it('opens at the chosen model, and brings the one the arrow keys reach into view', async () => {
    const models = Array.from({ length: 8 }, (_, index) => ({ ...MODELS[0], id: `bionodulo-private-m${index}`, name: `Model ${index}` }));
    setSetting('bionodulo.ai.assistantModel', 'bionodulo-private-m6');
    privately(models);
    await open();
    fireEvent.click(button()!);
    const row = (index: number) => screen.getByRole('menuitemradio', { name: new RegExp(`^Model ${index} `) });
    expect(row(6)).toHaveFocus();
    const seen = vi.mocked(Element.prototype.scrollIntoView);
    for (const index of [7, 0]) {
      seen.mockClear();
      fireEvent.keyDown(document.activeElement!, { key: 'ArrowDown' });
      expect(row(index)).toHaveFocus();
      expect(seen.mock.contexts).toEqual([row(index)]);
    }
  });

  it.each([
    ['free services answer', { private: false, models: [] }],
    ['the website does not say who answers', undefined],
    ['no model is listed', { private: true, models: [] }],
  ] as Array<[string, AssistantService | undefined]>)('is neither shown nor sent while %s, and the team is', async (_when, assistant) => {
    setSetting('bionodulo.ai.assistantModel', 'bionodulo-private-deep');
    offer(assistant);
    await open();
    expect(button()).toBeNull();
    await ask({ type: 'reply', content: 'Done' });
    expect(asked()).not.toHaveProperty('assistant_model');
    expect(asked()).toMatchObject({ team_id: 'team-a' });
  });

  describe('a chat that private AI answered', () => {
    const ENDED: AssistantService = { private: false, models: [] };

    /** Asks once with the second model, and ends the plan. */
    async function askThenEndThePlan() {
      setSetting('bionodulo.ai.assistantModel', 'bionodulo-private-deep');
      privately();
      const view = await open();
      await ask({ type: 'reply', content: 'PRIVATE_ANSWER' });
      act(() => offer(ENDED));
      expect(button()).toBeNull();
      return view;
    }

    it('still asks for private AI when the team has none any more, also after a reload, so that no free service reads it', async () => {
      const view = await askThenEndThePlan();
      await ask({ type: 'error', content: 'Private AI: this team is not on a paid plan.' });
      expect(JSON.stringify(asked().history)).toContain('PRIVATE_ANSWER');
      expect(asked()).toMatchObject({ assistant_model: 'bionodulo-private-deep' });
      view.unmount();

      await open();
      expect(screen.getByText('PRIVATE_ANSWER')).toBeInTheDocument();
      await ask({ type: 'error', content: 'Private AI: this team is not on a paid plan.' });
      expect(asked()).toMatchObject({ assistant_model: 'bionodulo-private-deep' });
    });

    it('does so too while the page does not know who answers', async () => {
      await askThenEndThePlan();
      act(() => store.set(cloudAccountAtom, null));
      await ask({ type: 'reply', content: 'Done' });
      expect(asked()).toMatchObject({ assistant_model: 'bionodulo-private-deep' });
    });

    it('is for private AI only also when its first question went out before the page knew who answers', async () => {
      store.set(cloudAccountAtom, null);
      const view = await open();
      const before = store.get(cloudAskAgainAtom);
      await ask({ type: 'reply', content: 'PRIVATE_ANSWER' });
      expect(asked()).not.toHaveProperty('assistant_model');
      // Who answered is asked of the website: its first model did.
      expect(store.get(cloudAskAgainAtom)).toBe(before + 1);
      act(() => privately());
      act(() => offer(ENDED));
      view.unmount();
      await open();
      await ask({ type: 'error', content: 'Private AI: this team is not on a paid plan.' });
      expect(asked()).toMatchObject({ assistant_model: 'bionodulo-private-swift' });
    });

    it('is not when the website says that free services answer, also if the team buys a plan later', async () => {
      store.set(cloudAccountAtom, null);
      const view = await open();
      await ask({ type: 'reply', content: 'FREE_ANSWER' });
      act(() => offer(ENDED));
      act(() => privately());
      act(() => offer(ENDED));
      view.unmount();
      await open();
      await ask({ type: 'reply', content: 'Done' });
      expect(asked()).not.toHaveProperty('assistant_model');
    });

    it('leaves a new chat to the free services', async () => {
      await askThenEndThePlan();
      fireEvent.click(screen.getByTitle('Sessions'));
      fireEvent.click(screen.getByRole('button', { name: /^New$/ }));
      await ask({ type: 'reply', content: 'Done' });
      expect(asked()).not.toHaveProperty('assistant_model');
    });

    it('goes on with the first model of the list when its own is gone', async () => {
      await askThenEndThePlan();
      act(() => privately([MODELS[0]]));
      await ask({ type: 'reply', content: 'Done' });
      expect(asked()).toMatchObject({ assistant_model: 'bionodulo-private-swift' });
      // And from then on it is that one's.
      act(() => offer(ENDED));
      await ask({ type: 'reply', content: 'Done' });
      expect(asked()).toMatchObject({ assistant_model: 'bionodulo-private-swift' });
    });
  });

  it('a draft that an error cut short can be applied beside the error', async () => {
    privately();
    store.set(cloudConfigAtom, cloudConfig('team-a'));
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const onApply = vi.fn();
    render(<AIWorkflowModal workflow={workflow({ id: 'wf-1' })} onClose={() => undefined} onApplyWorkflow={onApply} />);
    vi.mocked(apiPost).mockResolvedValueOnce({ steps: [
      { type: 'propose_changes', content: '', description: 'Trimming added', workflow: workflow({ name: 'Draft' }) },
      { type: 'error', content: 'Private AI: the credits of your team do not cover this.', status: 'error' },
    ] });
    fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), { target: { value: 'Build it' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Send' })); await Promise.resolve(); });
    expect(screen.getByRole('alert')).toHaveTextContent(/^Private AI: the credits of your team do not cover this\.$/);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Apply Changes' })); });
    expect(onApply).toHaveBeenCalledOnce();
  });

  it('is offered and sent on a desktop whose settings could not be read: a provider of one\'s own is not told of it', async () => {
    setSetting('bionodulo.ai.assistantModel', 'bionodulo-private-deep');
    privately();
    await open({ editorMode: false, team: null } as CloudConfig);
    expect(button()).toHaveTextContent('Deep 3.1');
    await ask({ type: 'reply', content: 'Done' });
    expect(asked()).toMatchObject({ assistant_model: 'bionodulo-private-deep' });
  });

  it('sends no team from a page that knows none', async () => {
    offer(undefined);
    await open({ editorMode: false, team: null } as CloudConfig);
    await ask({ type: 'reply', content: 'Done' });
    expect(asked()).not.toHaveProperty('team_id');
  });

  it('shows an error of private AI in the website\'s words alone, and asks for the account again', async () => {
    privately();
    await open();
    const before = store.get(cloudAskAgainAtom);
    const said = 'Private AI: this team is not on a paid plan, so it has no private AI. Nothing was sent.';
    await ask({ type: 'error', content: said });
    expect(screen.getByRole('alert')).toHaveTextContent(new RegExp(`^${said}$`));
    expect(store.get(cloudAskAgainAtom)).toBe(before + 1);

    await ask({ type: 'error', content: 'The hosted AI assistant is temporarily unavailable.' });
    expect(screen.getAllByRole('alert').at(-1)).toHaveTextContent('The assistant request failed: The hosted AI assistant is temporarily unavailable.');
    expect(store.get(cloudAskAgainAtom)).toBe(before + 1);
  });

  it('asks for the account again also when the request itself was refused', async () => {
    privately();
    await open();
    const before = store.get(cloudAskAgainAtom);
    vi.mocked(apiPost).mockRejectedValueOnce(new ApiError('refused', 503, '', { error: 'Private AI: it cannot answer at the moment.' }));
    fireEvent.change(screen.getByPlaceholderText('Ask about workflows...'), { target: { value: 'Help' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Send' })); await Promise.resolve(); });
    expect(await screen.findByRole('alert')).toHaveTextContent(/^Private AI: it cannot answer at the moment\.$/);
    expect(store.get(cloudAskAgainAtom)).toBe(before + 1);
  });

  it('is offered in Spanish', async () => {
    const { setLanguage } = await import('../i18n'); await setLanguage('es');
    privately();
    await open();
    fireEvent.click(button()!);
    const menu = screen.getByRole('menu', { name: 'Elegir el modelo' });
    expect(menu).toHaveTextContent('unos 20 créditos por respuesta');
    expect(menu).toHaveTextContent('cerca de 1 crédito por respuesta');
    expect(menu).toHaveTextContent('IA privada. No se guarda nada de lo que envías.');
  });
});
