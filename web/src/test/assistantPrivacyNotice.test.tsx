import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getDefaultStore } from 'jotai';
import AIWorkflowModal from '../components/modals/AIWorkflowModal';
import { streamAIChat } from '../api/aiChat';
import { cloudInviteSessionAtom } from '../auth/inviteSession';
import { setLanguage } from '../i18n';
import { cloudConfigAtom, type CloudConfig } from '../state/appAtoms';
import type { Workflow } from '../types';
import { browserStorageKey, resolveBrowserStorageScope } from '../utils/browserStorageScope';

// Whoever writes to the hosted model can read, at the end of the message field,
// where the message goes: an "i" whose text is its description and its tooltip.

const page = vi.hoisted(() => ({
  openExternal: vi.fn(),
  /** What the settings store says: whether it is the backend's copy, and its values. */
  known: true,
  editorMode: false,
  settings: {} as Record<string, string>,
}));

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
/** The owner's sentence. */
const SENTENCE = 'This assistant sends your messages, your workflow, attached files and the files and logs it reads to third-party AI providers on free tiers. Their terms may allow them to use this to improve their models. Do not send personal or confidential data.';

function setConfig(config: CloudConfig | null) {
  getDefaultStore().set(cloudConfigAtom, config);
}

const cloudEditor = () => setConfig({ editorMode: true, user: { id: 'user-a' }, team: { id: 'team-a' } } as CloudConfig);
const desktop = () => setConfig({ editorMode: false } as CloudConfig);

const open = () => render(<AIWorkflowModal workflow={WORKFLOW} onClose={() => undefined} onApplyWorkflow={() => undefined} />);
const noteIn = (root: HTMLElement) => root.querySelector<HTMLAnchorElement>(`a[href='${ADDRESS}']`);
const note = () => noteIn(document.body);
const field = () => screen.getByPlaceholderText(/Ask about workflows|Pregunta sobre flujos/);
const tooltip = () => screen.queryByRole('tooltip');
/** What a screen reader reads after the link's name. */
const described = () => document.getElementById(note()!.getAttribute('aria-describedby') ?? '')?.textContent ?? '';

beforeEach(async () => {
  localStorage.clear();
  Object.assign(page, { known: true, editorMode: false, settings: {} });
  page.openExternal.mockReset();
  vi.mocked(streamAIChat).mockReset();
  Element.prototype.scrollIntoView = vi.fn();
  getDefaultStore().set(cloudInviteSessionAtom, null);
  desktop();
  await setLanguage('en');
});

afterEach(async () => {
  cleanup();
  await setLanguage('en');
});

describe('the "i" in the message field', () => {
  it('stands inside the field\'s box as a link named for the page, described by the owner\'s sentence', () => {
    cloudEditor();
    open();
    expect(screen.getByRole('link', { name: 'What is sent' })).toBe(note());
    expect(note()).toHaveAccessibleDescription(SENTENCE);
    expect(note()!.parentElement).toBe(field().parentElement);
    expect(note()!.parentElement).toHaveClass('ai-input-box', 'has-note');
    // No paragraph above the field, and nothing shown until it is asked for.
    expect(tooltip()).toBeNull();
    expect(screen.getAllByText(SENTENCE)).toHaveLength(1);
    expect(screen.getByText(SENTENCE)).not.toBeVisible();
  });

  it('says where a message goes, what is sent, what may happen to it, and what not to send', () => {
    cloudEditor();
    open();
    for (const words of [
      /third-party AI providers/, /free tiers/, /messages/, /workflow/, /attached files/, /logs/,
      /improve their models/, /Do not send personal or confidential data/,
    ]) expect(described()).toMatch(words);
    expect(described()).not.toMatch(FIRMS);
  });

  it.each([
    ['the pointer', () => fireEvent.mouseEnter(note()!), () => fireEvent.mouseLeave(note()!)],
    ['the keyboard\'s focus', () => act(() => note()!.focus()), () => act(() => note()!.blur())],
  ])('shows the sentence as a tooltip under %s, and takes it away again', (_what, enter, leave) => {
    cloudEditor();
    open();
    enter();
    expect(tooltip()!.textContent).toBe(SENTENCE);
    // Outside the drawer, so that the drawer's edge cannot cut it.
    expect(tooltip()!.parentElement).toBe(document.body);
    leave();
    expect(tooltip()).toBeNull();
  });

  it('shows it also with tooltips turned off: it is the one notice of where data goes', () => {
    page.settings = { 'bionodulo.tooltipsEnabled': false as unknown as string };
    cloudEditor();
    open();
    fireEvent.mouseEnter(note()!);
    expect(tooltip()).toHaveTextContent(SENTENCE);
  });

  it('takes the tooltip away on Escape and leaves the drawer open; the next Escape is the drawer\'s', () => {
    cloudEditor();
    const dock = vi.fn();
    render(<div onKeyDown={event => { if (!event.defaultPrevented) dock(event.key); }}>
      <AIWorkflowModal workflow={WORKFLOW} onClose={() => undefined} onApplyWorkflow={() => undefined} />
    </div>);
    // Under the pointer while the focus is in the field, and with the focus on it.
    act(() => field().focus());
    fireEvent.mouseEnter(note()!);
    fireEvent.keyDown(field(), { key: 'Escape' });
    expect(tooltip()).toBeNull();
    expect(dock).not.toHaveBeenCalled();
    act(() => note()!.focus());
    fireEvent.keyDown(note()!, { key: 'Escape' });
    expect(tooltip()).toBeNull();
    expect(dock).not.toHaveBeenCalled();
    fireEvent.keyDown(note()!, { key: 'Escape' });
    expect(dock).toHaveBeenCalledWith('Escape');
  });

  it('opens the part of the privacy page about the AI services on a click and on Enter', async () => {
    cloudEditor();
    open();
    expect(note()).toHaveAttribute('href', ADDRESS);
    fireEvent.click(note()!);
    expect(page.openExternal).toHaveBeenLastCalledWith(ADDRESS);
    act(() => note()!.focus());
    await userEvent.setup().keyboard('{Enter}');
    expect(page.openExternal).toHaveBeenCalledTimes(2);
  });

  it('informs and does not block: the first message is sent as before', async () => {
    cloudEditor();
    open();
    fireEvent.change(field(), { target: { value: 'What is missing?' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Send' })); });
    expect(streamAIChat).toHaveBeenCalledOnce();
  });

  it('stays while the field is disabled, and is still read and followed', async () => {
    cloudEditor();
    vi.mocked(streamAIChat).mockImplementationOnce(() => new Promise<void>(() => undefined));
    open();
    fireEvent.change(field(), { target: { value: 'Wait' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Send' })); });
    expect(field()).toBeDisabled();
    expect(note()).toBeVisible();
    fireEvent.mouseEnter(note()!);
    expect(tooltip()).toHaveTextContent(SENTENCE);
    fireEvent.click(note()!);
    expect(page.openExternal).toHaveBeenCalledWith(ADDRESS);
  });

  it('stands in the large window too, where Escape takes the tooltip and keeps the window', async () => {
    cloudEditor();
    open();
    await act(async () => { fireEvent.click(screen.getByTitle('Open in window')); });
    const link = noteIn(screen.getByRole('dialog'))!;
    expect(link).toHaveAccessibleDescription(SENTENCE);
    act(() => link.focus());
    fireEvent.keyDown(link, { key: 'Escape' });
    expect(tooltip()).toBeNull();
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    fireEvent.keyDown(link, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('is there for a person who has old chats', () => {
    const key = browserStorageKey('bionodulo-ai-sessions', resolveBrowserStorageScope({ editorMode: false } as CloudConfig, false));
    localStorage.setItem(key!, JSON.stringify([{ id: 'old', name: 'Old chat', createdAt: 1, turns: [
      { id: 'a', role: 'user', content: 'An old question' }, { id: 'b', role: 'assistant', content: 'An old answer' },
    ] }]));
    open();
    expect(screen.getByText('An old question')).toBeInTheDocument();
    expect(described()).toMatch(/improve their models/);
  });

  it('is there in Spanish', async () => {
    await setLanguage('es');
    cloudEditor();
    open();
    await waitFor(() => expect(described()).toMatch(/proveedores de IA externos/));
    expect(note()).toHaveAttribute('aria-label', 'Qué se envía');
    expect(described()).toMatch(/planes gratuitos/);
    expect(described()).toMatch(/mejorar sus modelos/);
    expect(described()).toMatch(/No envíes datos personales ni confidenciales/);
    expect(described()).not.toMatch(FIRMS);
    fireEvent.mouseEnter(note()!);
    expect(tooltip()!.textContent).toBe(described());
  });
});

describe('when the "i" may be left out', () => {
  it('in the desktop app without a key it is there, and says when it counts', () => {
    open();
    expect(described()).toMatch(/^Without a key of your own/);
  });

  it.each([
    ['a key of one\'s own', { 'bionodulo.llm.apiKey': '***' }],
    ['an address of one\'s own', { 'bionodulo.llm.baseUrl': 'http://localhost:11434/v1' }],
    ['a LiteLLM proxy', { 'bionodulo.llm.provider': 'litellm' }],
  ])('in the desktop app with %s it is not, and the field keeps no room for it', (_what, settings) => {
    page.settings = settings;
    open();
    expect(field()).toBeInTheDocument();
    expect(note()).toBeNull();
    expect(field().parentElement).not.toHaveClass('has-note');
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
    expect(described()).toMatch(/^This assistant sends/);
    view.unmount();
    // Before the configuration has arrived, the build says so.
    setConfig(null);
    page.editorMode = true;
    open();
    expect(described()).toMatch(/^This assistant sends/);
  });
});
