import { act, fireEvent, render, screen } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import LeftRail from '../components/layout/LeftRail';
import { PANELS } from '../features/panels/panelRegistry';
import i18n, { setLanguage } from '../i18n';
import { consoleOpenAtom, editorBoundsAtom, openPanelsAtom, railPinnedAtom, rightDockedPanelsAtom } from '../state/layoutAtoms';
import { setKeybinding } from '../state/keybindings';
import { installTestCommands, type TestCommands } from './helpers/commands';

const store = getDefaultStore();

/** The rail from top to bottom: button names without their shortcut, '|' for a separator, '~' for the gap. */
function railLayout(container: HTMLElement): string[] {
  return [...container.querySelectorAll('nav.left-rail .rail-btn, nav.left-rail .rail-sep, nav.left-rail .rail-spacer')].map(element => {
    if (element.classList.contains('rail-sep')) return '|';
    if (element.classList.contains('rail-spacer')) return '~';
    return (element.getAttribute('aria-label') ?? '').replace(/ \(.*\)$/, '');
  });
}

describe('LeftRail', () => {
  let commands: TestCommands;

  beforeEach(async () => {
    await setLanguage('en');
    commands = installTestCommands();
  });

  afterEach(() => {
    commands.dispose();
    vi.useRealTimers();
    store.set(openPanelsAtom, []);
    store.set(consoleOpenAtom, false);
    store.set(railPinnedAtom, []);
    store.set(rightDockedPanelsAtom, {});
    store.set(editorBoundsAtom, { windowWidth: window.innerWidth, width: Math.max(0, window.innerWidth - 64), height: Math.max(0, window.innerHeight - 76) });
  });

  it('renders built-in rail labels from the active locale', async () => {
    await setLanguage('es');

    render(<LeftRail />);

    expect(screen.getByRole('button', { name: 'Archivos (Ctrl+1)' })).toHaveTextContent('Archivos');
    expect(screen.getByRole('button', { name: 'Nodos (Ctrl+2)' })).toHaveTextContent('Nodos');
    expect(screen.queryByRole('button', { name: 'Inspector' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Plantillas (Ctrl+3)' })).toHaveTextContent('Plantillas');
    expect(screen.getByRole('button', { name: 'Más paneles' })).toHaveAttribute('aria-haspopup', 'menu');
    expect(screen.queryByRole('button', { name: /^HPC/ })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Ayuda' })).toHaveAttribute('aria-haspopup', 'menu');
    expect(screen.getByRole('button', { name: 'Consola (Ctrl+7)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Ajustes (Ctrl+,)' })).toBeInTheDocument();
  });

  it('shows Nodes, Templates and Files at the top, More under them, and Help, Console, Account and Settings at the bottom', () => {
    const { container } = render(<LeftRail />);
    expect(railLayout(container)).toEqual([
      'Nodes', 'Templates', 'Files', '|', 'More panels', '~', 'Help', 'Console', 'Account', 'Settings',
    ]);
    // Signed out on a local host: the machine's panels are one step away, cloud compute is not offered.
    for (const name of [/^Environment/, /^Runtime artifacts/, /^Cloud compute/]) {
      expect(screen.queryByRole('button', { name })).not.toBeInTheDocument();
    }
  });

  it('names the three primary panels under their icons, each with an icon of its own', () => {
    const { container } = render(<LeftRail />);
    const labelled = [...container.querySelectorAll('.rail-btn.has-label')];
    expect(labelled.map(button => button.querySelector('.rail-btn-label')?.textContent)).toEqual(['Nodes', 'Templates', 'Files']);
    const drawings = labelled.map(button => button.querySelector('svg')?.innerHTML);
    expect(new Set(drawings).size).toBe(3);
    // The name is in the accessible name once: the visible copy is decoration.
    expect(screen.getByRole('button', { name: 'Nodes (Ctrl+2)' }).querySelector('.rail-btn-label')).toHaveAttribute('aria-hidden', 'true');
    expect(screen.getByRole('button', { name: 'Console (Ctrl+7)' }).querySelector('.rail-btn-label')).toBeNull();
  });

  it('runs the command behind each button', () => {
    render(<LeftRail />);

    fireEvent.click(screen.getByRole('button', { name: 'Templates (Ctrl+3)' }));
    expect(commands.services.togglePanel).toHaveBeenCalledExactlyOnceWith('templates');

    fireEvent.click(screen.getByRole('button', { name: 'Console (Ctrl+7)' }));
    expect(commands.services.toggleConsole).toHaveBeenCalledOnce();
    expect(commands.services.toggleRunsDrawer).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Account' }));
    expect(commands.services.togglePanel).toHaveBeenLastCalledWith('user');
  });

  it('lights every open panel and the open console independently', () => {
    render(<LeftRail />);
    const nodes = screen.getByRole('button', { name: 'Nodes (Ctrl+2)' });
    const consoleButton = screen.getByRole('button', { name: 'Console (Ctrl+7)' });
    expect(nodes).not.toHaveClass('active');
    expect(nodes).toHaveAttribute('aria-pressed', 'false');
    expect(consoleButton).not.toHaveClass('active');

    act(() => store.set(openPanelsAtom, ['nodes']));
    expect(nodes).toHaveClass('active');
    expect(nodes).toHaveAttribute('aria-pressed', 'true');

    // The console is not a panel: opening it leaves the panel's button lit.
    act(() => store.set(consoleOpenAtom, true));
    expect(consoleButton).toHaveClass('active');
    expect(nodes).toHaveClass('active');

    // Every open panel that is shown is lit, not only the one opened last.
    act(() => {
      store.set(editorBoundsAtom, { windowWidth: 1600, width: 1536, height: 800 });
      store.set(rightDockedPanelsAtom, { data: true });
      store.set(openPanelsAtom, ['nodes', 'data']);
    });
    expect(nodes).toHaveClass('active');
    expect(screen.getByRole('button', { name: 'Files (Ctrl+1)' })).toHaveClass('active');

    act(() => store.set(openPanelsAtom, []));
    expect(nodes).not.toHaveClass('active');
    expect(consoleButton).toHaveClass('active');
  });

  it('shows a panel that waits out of sight as waiting, not pressed, and says pressing it brings it back', () => {
    render(<LeftRail />);
    // A left and a right panel do not both fit beside 480 px of canvas in 1024 px: the one opened last shows.
    act(() => {
      store.set(editorBoundsAtom, { windowWidth: 1024, width: 960, height: 700 });
      store.set(rightDockedPanelsAtom, { data: true });
      store.set(openPanelsAtom, ['data', 'nodes']);
    });
    const files = screen.getByRole('button', { name: 'Files (Ctrl+1). Hidden for lack of room. Press to bring it back.' });
    const nodes = screen.getByRole('button', { name: 'Nodes (Ctrl+2)' });
    expect(nodes).toHaveAttribute('aria-pressed', 'true');
    expect(nodes).not.toHaveClass('is-waiting');
    expect(files).toHaveAttribute('aria-pressed', 'false');
    expect(files).toHaveClass('is-waiting');
    expect(files).not.toHaveClass('active');

    // At a width that holds both, nothing waits.
    act(() => store.set(editorBoundsAtom, { windowWidth: 1600, width: 1536, height: 800 }));
    expect(files).toHaveAttribute('aria-pressed', 'true');
    expect(files).not.toHaveClass('is-waiting');
    expect(files).toHaveAccessibleName('Files (Ctrl+1)');
  });

  it('shows the binding in effect, and none once it is cleared', () => {
    render(<LeftRail />);

    act(() => setKeybinding('rail.nodes', 'Alt+N'));
    expect(screen.getByRole('button', { name: 'Nodes (Alt+N)' })).toBeInTheDocument();

    act(() => setKeybinding('rail.nodes', ''));
    expect(screen.getByRole('button', { name: 'Nodes' })).toBeInTheDocument();
  });

  it('has no More button in the cloud editor while signed out: nothing would be in it', () => {
    const { container } = render(<LeftRail />);
    expect(container.querySelectorAll('.rail-sep')).toHaveLength(1);

    act(() => commands.setContext({ editorMode: true }));

    expect(screen.queryByRole('button', { name: 'More panels' })).not.toBeInTheDocument();
    expect(container.querySelectorAll('.rail-sep')).toHaveLength(0);
    expect(railLayout(container)).toEqual(['Nodes', 'Templates', 'Files', '~', 'Help', 'Console', 'Account', 'Settings']);
  });

  it('shows Cloud compute as a button of its own in the hosted editor, where More would hold nothing else', () => {
    act(() => commands.setContext({ editorMode: true, signedIn: true }));
    const { container } = render(<LeftRail />);
    expect(railLayout(container)).toEqual([
      'Nodes', 'Templates', 'Files', '|', 'Cloud compute', '~', 'Help', 'Console', 'Account', 'Settings',
    ]);
  });

  it('names a panel of More under its icon while it is open or kept in the rail, as the panels above it', () => {
    act(() => commands.setContext({ editorMode: true, signedIn: true }));
    const { container, unmount } = render(<LeftRail />);
    const names = () => [...container.querySelectorAll('.rail-btn.has-label .rail-btn-label')].map(label => label.textContent);
    expect(names()).toEqual(['Nodes', 'Templates', 'Files', 'Cloud compute']);
    unmount();

    act(() => {
      commands.setContext({ editorMode: false, signedIn: false });
      store.set(railPinnedAtom, ['runtimeArtifacts']);
      store.set(openPanelsAtom, ['environments']);
    });
    const local = render(<LeftRail />);
    expect([...local.container.querySelectorAll('.rail-btn.has-label .rail-btn-label')].map(label => label.textContent))
      .toEqual(['Nodes', 'Templates', 'Files', 'Environment', 'Runtime artifacts']);
  });

  it('calls each panel by one name on its rail button and in its command title', async () => {
    for (const language of ['en', 'es'] as const) {
      await setLanguage(language);
      for (const panel of PANELS) {
        const name = i18n.t(panel.titleKey).toLocaleLowerCase(language);
        // "Open nodes", "Settings": the command's title is, or ends with, the panel's name.
        const title = i18n.t(panel.commandTitleKey).toLocaleLowerCase(language);
        expect(title === name || title.endsWith(` ${name}`), `${language} ${panel.id}: "${title}" names "${name}"`).toBe(true);
      }
    }
    await setLanguage('en');
    // Compute shows for an account, Issues while there is something to show.
    act(() => commands.setContext({ signedIn: true, hasIssues: true }));
    render(<LeftRail />);
    const labels = [...document.querySelectorAll('nav.left-rail .rail-btn')].map(button => button.getAttribute('aria-label') ?? '');
    for (const panel of PANELS.filter(candidate => candidate.rail !== 'more')) {
      const name = i18n.t(panel.titleKey);
      expect(labels.some(label => label === name || label.startsWith(`${name} (`)), panel.id).toBe(true);
    }
  });

  it('hides the tooltip on a press and keeps it away until the pointer has left the button', () => {
    vi.useFakeTimers();
    render(<LeftRail />);
    const nodes = screen.getByRole('button', { name: 'Nodes (Ctrl+2)' });
    const hover = () => { fireEvent.mouseEnter(nodes.parentElement!); act(() => { vi.advanceTimersByTime(400); }); };

    hover();
    expect(screen.getByRole('tooltip')).toHaveTextContent('NodesCtrl+2');

    fireEvent.pointerDown(nodes);
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
    // The click focuses the button; the pointer is still over it.
    fireEvent.focus(nodes);
    hover();
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();

    fireEvent.mouseLeave(nodes.parentElement!);
    hover();
    expect(screen.getByRole('tooltip')).toBeInTheDocument();
  });
});
