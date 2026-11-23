import { act, fireEvent, render, screen } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import LeftRail from '../components/layout/LeftRail';
import { setLanguage } from '../i18n';
import { consoleOpenAtom, openPanelsAtom, railPinnedAtom } from '../state/layoutAtoms';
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

    // Every open panel is lit, not only the one opened last.
    act(() => store.set(openPanelsAtom, ['nodes', 'data']));
    expect(nodes).toHaveClass('active');
    expect(screen.getByRole('button', { name: 'Files (Ctrl+1)' })).toHaveClass('active');

    act(() => store.set(openPanelsAtom, []));
    expect(nodes).not.toHaveClass('active');
    expect(consoleButton).toHaveClass('active');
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
