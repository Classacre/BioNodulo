import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import { getDefaultStore } from 'jotai';
import { cloudConfigAtom, type CloudConfig } from '../state/appAtoms';
import { getRecentWorkflows, rememberRecentWorkflow } from '../state/recentWorkflows';
import { resolveBrowserStorageScope } from '../utils/browserStorageScope';
import { DOCS_URL, RELEASE_NOTES_URL, REPORT_ISSUE_URL } from '../utils/links';
import { installTestCommands } from './helpers/commands';

const LOCAL = { editorMode: false, cloudMode: false } as CloudConfig;

describe('Help > Welcome', () => {
  let fetchSpy: ReturnType<typeof vi.fn>;
  let open: ReturnType<typeof vi.spyOn>;

  beforeEach(async () => {
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    getDefaultStore().set(cloudConfigAtom, LOCAL);
    fetchSpy = vi.fn(async () => new Response('[]'));
    vi.stubGlobal('fetch', fetchSpy);
    open = vi.spyOn(window, 'open').mockImplementation(() => null);
  });

  afterEach(() => {
    getDefaultStore().set(cloudConfigAtom, null);
    vi.unstubAllGlobals();
    open.mockRestore();
    localStorage.clear();
  });

  async function renderWelcome(props: { onClose?: () => void; onOpenRecent?: (entry: unknown) => void } = {}) {
    const { default: GettingStartedModal } = await import('../components/modals/GettingStartedModal');
    render(<GettingStartedModal onClose={props.onClose ?? (() => undefined)} onOpenRecent={props.onOpenRecent} />);
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });
    return screen.getByRole('dialog');
  }

  it('is one page with four quick-start steps that work as written', async () => {
    // The Run key is read from the binding table, so it is the one in effect.
    const commands = installTestCommands();
    onTestFinished(() => commands.dispose());
    const dialog = await renderWelcome();

    expect(dialog).toHaveAccessibleName('Welcome to BioNodulo');
    expect(within(dialog).queryByRole('tab')).not.toBeInTheDocument();
    expect(within(dialog).queryByText("What's New")).not.toBeInTheDocument();
    const steps = within(dialog).getAllByRole('listitem').map(item => item.textContent);
    expect(steps).toEqual([
      'Start from a template: open Templates in the left rail and pick one.',
      'Double-click the canvas to add a node.',
      "Drag from a node's output port to another node's input port to connect them.",
      'Press Ctrl+Enter to run the workflow.',
    ]);
    expect(within(dialog).getByText('Ctrl+Enter').tagName).toBe('KBD');
  });

  it('names the Run button when Run has no key', async () => {
    const dialog = await renderWelcome();
    expect(within(dialog).getByText('Press Run in the top bar to run the workflow.')).toBeInTheDocument();
  });

  it('shows the version, the language and starts on Close', async () => {
    const dialog = await renderWelcome();
    expect(within(dialog).getByText(`BioNodulo ${__APP_VERSION__}`)).toBeInTheDocument();
    expect(__APP_VERSION__).toMatch(/^\d+\.\d+\.\d+/);
    expect(within(dialog).getByRole('combobox', { name: 'Language' })).toHaveDisplayValue('English');
    expect(within(dialog).getByRole('button', { name: 'Close' })).toHaveFocus();
    expect(within(dialog).queryByRole('checkbox')).not.toBeInTheDocument();
  });

  it('makes no network request and carries no bundled changelog', async () => {
    const dialog = await renderWelcome();
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(localStorage.getItem('bionodulo.releases.cache')).toBeNull();
    expect(dialog).not.toHaveTextContent(/2\.0|Alpha 1\.|GitHub releases/);
  });

  it('links to the documentation, the release notes and the issue tracker, each said to open in the browser', async () => {
    const dialog = await renderWelcome();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Documentation (opens in your browser)' }));
    expect(open).toHaveBeenLastCalledWith(`${DOCS_URL}/getting-started/introduction`, '_blank', 'noopener,noreferrer');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Release notes (opens in your browser)' }));
    expect(open).toHaveBeenLastCalledWith(RELEASE_NOTES_URL, '_blank', 'noopener,noreferrer');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Report a problem (opens in your browser)' }));
    expect(open).toHaveBeenLastCalledWith(REPORT_ISSUE_URL, '_blank', 'noopener,noreferrer');
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('lists recent workflows with labelled Open, Tags and Remove buttons', async () => {
    const scope = resolveBrowserStorageScope(LOCAL);
    rememberRecentWorkflow({ id: 'recent-1', name: 'RNA QC', source: 'template', nodeCount: 3, filename: 'rna.json' }, scope);
    rememberRecentWorkflow({ id: 'recent-2', name: 'Older workflow', source: 'manual', nodeCount: 1 }, scope);
    const onOpenRecent = vi.fn();
    const onClose = vi.fn();
    const dialog = await renderWelcome({ onOpenRecent, onClose });

    expect(within(dialog).getByRole('heading', { name: 'Recent workflows' })).toBeInTheDocument();
    expect(within(dialog).getByText((_, node) => node?.textContent === 'Template - 3 nodes - just now')).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole('button', { name: 'Edit the tags of RNA QC' }));
    const tags = within(dialog).getByRole('textbox', { name: 'Edit tags (comma-separated)' });
    fireEvent.change(tags, { target: { value: 'rna, qc' } });
    fireEvent.keyDown(tags, { key: 'Enter' });
    fireEvent.blur(tags);
    expect(getRecentWorkflows(scope).find(entry => entry.id === 'recent-1')?.tags).toEqual(['rna', 'qc']);
    fireEvent.click(within(dialog).getByRole('button', { name: '#qc' }));
    expect(within(dialog).queryByText('Older workflow')).not.toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'All' }));

    fireEvent.click(within(dialog).getByRole('button', { name: 'Remove Older workflow from recent workflows' }));
    expect(within(dialog).queryByText('Older workflow')).not.toBeInTheDocument();
    expect(getRecentWorkflows(scope).map(entry => entry.id)).toEqual(['recent-1']);

    fireEvent.click(within(dialog).getByRole('button', { name: 'Open RNA QC' }));
    expect(onOpenRecent).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ id: 'recent-1' }));
    expect(onClose).toHaveBeenCalledOnce();
  });

  it('replaces recent names immediately on team, account, and guest transitions', async () => {
    const store = getDefaultStore();
    const a = { editorMode: true, cloudMode: true, user: { id: 'a' }, team: { id: 'a' } } as CloudConfig;
    const b = { ...a, team: { id: 'b' } } as CloudConfig;
    rememberRecentWorkflow({ id: 'same', name: 'A private graph', source: 'import', thumbnailUrl: 'data:image/svg+xml,A' }, resolveBrowserStorageScope(a));
    rememberRecentWorkflow({ id: 'same', name: 'B private graph', source: 'import' }, resolveBrowserStorageScope(b));
    rememberRecentWorkflow({ id: 'legacy', name: 'Legacy desktop graph', source: 'import' });
    store.set(cloudConfigAtom, a);
    await renderWelcome({ onOpenRecent: () => undefined });
    expect(screen.getByText('A private graph')).toBeInTheDocument();
    act(() => store.set(cloudConfigAtom, b));
    expect(screen.queryByText('A private graph')).not.toBeInTheDocument();
    expect(screen.getByText('B private graph')).toBeInTheDocument();
    act(() => store.set(cloudConfigAtom, { ...b, user: { id: 'other' } } as CloudConfig));
    expect(screen.queryByText('B private graph')).not.toBeInTheDocument();
    act(() => store.set(cloudConfigAtom, { editorMode: true, user: null, team: null } as CloudConfig));
    expect(screen.queryByText('Legacy desktop graph')).not.toBeInTheDocument();
  });

  it('renders in the active locale', async () => {
    const { setLanguage } = await import('../i18n');
    await setLanguage('es');
    const dialog = await renderWelcome();
    expect(dialog).toHaveAccessibleName('Bienvenido a BioNodulo');
    expect(within(dialog).getByText('Inicio rápido')).toBeInTheDocument();
    expect(within(dialog).getByText('Haz doble clic en el lienzo para añadir un nodo.')).toBeInTheDocument();
    expect(within(dialog).getByRole('combobox', { name: 'Idioma' })).toHaveDisplayValue('Español');
    expect(within(dialog).getByRole('button', { name: 'Notas de versión (se abre en tu navegador)' })).toBeInTheDocument();
  });
});
