import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getDefaultStore } from 'jotai';
import AIWorkflowModal from '../components/modals/AIWorkflowModal';
import { streamAIChat } from '../api/aiChat';
import { cloudInviteSessionAtom } from '../auth/inviteSession';
import { setLanguage } from '../i18n';
import { cloudConfigAtom, type CloudConfig } from '../state/appAtoms';
import type { Workflow } from '../types';
import { browserStorageKey, resolveBrowserStorageScope } from '../utils/browserStorageScope';

// Whoever writes to the hosted model reads first where the message goes.

const page = vi.hoisted(() => ({
  runtime: undefined as unknown,
  openExternal: vi.fn(),
  /** What the settings store says: whether it is the backend's copy, and its values. */
  known: true,
  editorMode: false,
  settings: {} as Record<string, string>,
}));

vi.mock('../mcp/runtime', () => ({ getMcpRuntime: () => page.runtime }));
vi.mock('../api/aiChat', () => ({ streamAIChat: vi.fn(async () => undefined) }));
vi.mock('../api/client', async importOriginal => ({
  ...await importOriginal<typeof import('../api/client')>(),
  apiGet: vi.fn(async () => ({ skills: [] })),
}));
vi.mock('../utils/links', async importOriginal => ({
  ...await importOriginal<typeof import('../utils/links')>(),
  openExternal: page.openExternal,
}));
vi.mock('../settings/store', async importOriginal => {
  const store = await importOriginal<typeof import('../settings/store')>();
  return {
    ...store,
    useSettingsAsBackend: () => page.known,
    useSettingsEditorMode: () => page.editorMode,
    useSetting: (key: Parameters<typeof store.getSetting>[0]) => [page.settings[key] ?? store.getSetting(key), () => undefined],
  };
});

const WORKFLOW = { id: 'wf-1', version: '2.0', app: 'bionodulo', name: 'Counts', description: '', nodes: [], edges: [], outputs: {} } as Workflow;
const ADDRESS = 'https://bionodulo.com/legal/privacy#ai-services';
const FIRMS = /nvidia|openrouter|groq|9router/i;

function setConfig(config: CloudConfig | null) {
  getDefaultStore().set(cloudConfigAtom, config);
}

const cloudEditor = () => setConfig({ editorMode: true, user: { id: 'user-a' }, team: { id: 'team-a' } } as CloudConfig);
const desktop = () => setConfig({ editorMode: false } as CloudConfig);

const open = () => render(<AIWorkflowModal workflow={WORKFLOW} onClose={() => undefined} onApplyWorkflow={() => undefined} />);
const noteIn = (root: HTMLElement) => root.querySelector<HTMLAnchorElement>(`a[href='${ADDRESS}']`)?.closest('p') ?? null;
const note = () => noteIn(document.body);
const field = () => screen.getByPlaceholderText(/Ask about workflows|Pregunta sobre flujos/);

beforeEach(async () => {
  localStorage.clear();
  Object.assign(page, { runtime: undefined, known: true, editorMode: false, settings: {} });
  page.openExternal.mockReset();
  vi.mocked(streamAIChat).mockClear();
  Element.prototype.scrollIntoView = vi.fn();
  getDefaultStore().set(cloudInviteSessionAtom, null);
  desktop();
  await setLanguage('en');
});

afterEach(async () => {
  cleanup();
  await setLanguage('en');
});

describe('the note beside the assistant\'s input field', () => {
  it('says where a message goes, what is sent, what may happen to it, and what not to send', () => {
    cloudEditor();
    open();
    const text = note()!.textContent!;
    for (const words of [
      /third-party AI providers/, /free tiers/, /messages/, /workflow/, /attached files/, /logs/,
      /improve their models/, /Do not send personal or confidential data/,
    ]) expect(text).toMatch(words);
    expect(text).not.toMatch(FIRMS);
    // Beside the field: in the same footer, and no click away.
    expect(note()!.parentElement).toContainElement(field());
  });

  it('leads to the part of the privacy page about the AI services', () => {
    cloudEditor();
    open();
    const link = within(note()!).getByRole('link');
    expect(link).toHaveAttribute('href', ADDRESS);
    fireEvent.click(link);
    expect(page.openExternal).toHaveBeenCalledWith(ADDRESS);
  });

  it('informs and does not block: the first message is sent as before', async () => {
    cloudEditor();
    open();
    expect(within(note()!).queryByRole('checkbox')).toBeNull();
    expect(within(note()!).queryByRole('button')).toBeNull();
    fireEvent.change(field(), { target: { value: 'What is missing?' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Send' })); });
    expect(streamAIChat).toHaveBeenCalledOnce();
  });

  it('stands in the large window too', async () => {
    cloudEditor();
    open();
    await act(async () => { fireEvent.click(screen.getByTitle('Open in window')); });
    expect(noteIn(screen.getByRole('dialog'))).toHaveTextContent(/third-party AI providers/);
  });

  it('is there for a person who has old chats', () => {
    const key = browserStorageKey('bionodulo-ai-sessions', resolveBrowserStorageScope({ editorMode: false } as CloudConfig, false));
    localStorage.setItem(key!, JSON.stringify([{ id: 'old', name: 'Old chat', createdAt: 1, turns: [
      { id: 'a', role: 'user', content: 'An old question' }, { id: 'b', role: 'assistant', content: 'An old answer' },
    ] }]));
    open();
    expect(screen.getByText('An old question')).toBeInTheDocument();
    expect(note()).toHaveTextContent(/improve their models/);
  });

  it('is there in Spanish', async () => {
    await setLanguage('es');
    cloudEditor();
    open();
    await waitFor(() => expect(note()).toHaveTextContent(/proveedores de IA externos/));
    expect(note()).toHaveTextContent(/planes gratuitos/);
    expect(note()).toHaveTextContent(/mejorar sus modelos/);
    expect(note()).toHaveTextContent(/No envíes datos personales ni confidenciales/);
    expect(note()!.textContent).not.toMatch(FIRMS);
    expect(within(note()!).getByRole('link')).toHaveAttribute('href', ADDRESS);
  });
});

describe('when the note may be left out', () => {
  it('in the desktop app without a key it is there, and says when it counts', () => {
    open();
    expect(note()).toHaveTextContent(/^Without a key of your own/);
  });

  it.each([
    ['a key of one\'s own', { 'bionodulo.llm.apiKey': '***' }],
    ['an address of one\'s own', { 'bionodulo.llm.baseUrl': 'http://localhost:11434/v1' }],
    ['a LiteLLM proxy', { 'bionodulo.llm.provider': 'litellm' }],
  ])('in the desktop app with %s it is not', (_what, settings) => {
    page.settings = settings;
    open();
    expect(field()).toBeInTheDocument();
    expect(note()).toBeNull();
  });

  it.each([
    ['another provider without a key', { 'bionodulo.llm.provider': 'anthropic' }],
    ['an address of blanks', { 'bionodulo.llm.baseUrl': '  ' }],
  ])('%s does not count: the hosted model answers', (_what, settings) => {
    page.settings = settings;
    open();
    expect(note()).toBeInTheDocument();
  });

  it('a key that the page cannot be sure of does not count', () => {
    page.settings = { 'bionodulo.llm.apiKey': '***' };
    page.known = false;
    open();
    expect(note()).toBeInTheDocument();
  });

  it('the cloud editor always has it, also with a key left in the browser\'s settings', () => {
    page.settings = { 'bionodulo.llm.apiKey': '***', 'bionodulo.llm.baseUrl': 'http://localhost:11434/v1' };
    cloudEditor();
    const view = open();
    expect(note()).toHaveTextContent(/^This assistant sends/);
    view.unmount();
    // Before the configuration has arrived, the build says so.
    setConfig(null);
    page.editorMode = true;
    open();
    expect(note()).toHaveTextContent(/^This assistant sends/);
  });

  it('an MCP host answers with its own AI, so it has none', () => {
    page.runtime = { sendMessage: vi.fn() };
    cloudEditor();
    open();
    expect(screen.getByPlaceholderText('Ask your host AI about this workflow...')).toBeInTheDocument();
    expect(note()).toBeNull();
  });
});
