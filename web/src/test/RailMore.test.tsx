import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { createStore, getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, onTestFinished } from 'vitest';
import LeftRail from '../components/layout/LeftRail';
import { setLanguage } from '../i18n';
import { openPanelsAtom, railPinnedAtom } from '../state/layoutAtoms';
import { installTestCommands, type TestCommands } from './helpers/commands';

const store = getDefaultStore();

function openMore(): HTMLElement {
  fireEvent.click(screen.getByRole('button', { name: 'More panels' }));
  return screen.getByRole('menu', { name: 'More panels' });
}

function panelRows(menu: HTMLElement): (string | null | undefined)[] {
  return within(menu).getAllByRole('menuitem').map(item => item.querySelector('.bio-context-item-label')?.textContent);
}

describe('the rail\'s More menu', () => {
  let commands: TestCommands;

  beforeEach(async () => {
    await setLanguage('en');
    localStorage.removeItem('bionodulo.rail.pinned');
    commands = installTestCommands({ signedIn: true });
  });

  afterEach(() => {
    commands.dispose();
    store.set(openPanelsAtom, []);
    store.set(railPinnedAtom, []);
    localStorage.removeItem('bionodulo.rail.pinned');
  });

  it('lists Environment, Runtime artifacts and Cloud compute, and opens the one chosen', () => {
    render(<LeftRail />);
    const menu = openMore();
    expect(panelRows(menu)).toEqual(['Environment', 'Runtime artifacts', 'Cloud compute']);
    // The row teaches the panel's shortcut.
    expect(within(menu).getByRole('menuitem', { name: 'Environment' })).toHaveAttribute('aria-keyshortcuts', 'Control+4');

    fireEvent.click(within(menu).getByRole('menuitem', { name: 'Runtime artifacts' }));
    expect(commands.services.togglePanel).toHaveBeenCalledExactlyOnceWith('runtimeArtifacts');
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
  });

  it('leaves out what this editor does not offer', () => {
    act(() => commands.setContext({ signedIn: false }));
    render(<LeftRail />);
    expect(panelRows(openMore())).toEqual(['Environment', 'Runtime artifacts']);
  });

  it('gives a lone panel its rail button instead of a More menu with one row, and keeps the pins for later', () => {
    act(() => commands.setContext({ editorMode: true, signedIn: true }));
    render(<LeftRail />);
    // The hosted editor, signed in: Cloud compute is all More would hold.
    expect(screen.queryByRole('button', { name: 'More panels' })).not.toBeInTheDocument();
    const compute = screen.getByRole('button', { name: 'Cloud compute' });
    expect(compute).not.toHaveClass('active');
    const order = [...document.querySelectorAll('nav.left-rail .rail-btn, nav.left-rail .rail-sep')]
      .map(element => element.getAttribute('aria-label') ?? '|');
    expect(order.slice(0, 5)).toEqual(['Nodes (Ctrl+2)', 'Templates (Ctrl+3)', 'Files (Ctrl+1)', '|', 'Cloud compute']);
    fireEvent.click(compute);
    expect(commands.services.togglePanel).toHaveBeenCalledExactlyOnceWith('compute');
    act(() => store.set(openPanelsAtom, ['compute']));
    expect(screen.getByRole('button', { name: 'Cloud compute' })).toHaveClass('active');
    act(() => store.set(openPanelsAtom, []));
    expect(screen.getByRole('button', { name: 'Cloud compute' })).toBeInTheDocument();

    // A pin chosen earlier is still in force once More has a second row.
    act(() => store.set(railPinnedAtom, ['compute']));
    act(() => commands.setContext({ editorMode: false, signedIn: true }));
    expect(screen.getByRole('button', { name: 'Cloud compute' })).toBeInTheDocument();
    const menu = openMore();
    expect(panelRows(menu)).toEqual(['Environment', 'Runtime artifacts', 'Cloud compute']);
    expect(within(menu).getByRole('menuitemcheckbox', { name: 'Keep Cloud compute in the rail' })).toHaveAttribute('aria-checked', 'true');
    fireEvent.click(within(menu).getByRole('menuitemcheckbox', { name: 'Keep Cloud compute in the rail' }));
    expect(screen.queryByRole('button', { name: 'Cloud compute' })).not.toBeInTheDocument();
  });

  it('shows the icon of a panel opened from More in the rail while it is open', () => {
    render(<LeftRail />);
    expect(screen.queryByRole('button', { name: /^Environment/ })).not.toBeInTheDocument();

    act(() => store.set(openPanelsAtom, ['environments']));
    const button = screen.getByRole('button', { name: 'Environment (Ctrl+4)' });
    expect(button).toHaveClass('active');
    // Between the primary panels and More.
    const order = [...document.querySelectorAll('nav.left-rail .rail-btn')].map(element => element.getAttribute('aria-label'));
    expect(order.slice(3, 5)).toEqual(['Environment (Ctrl+4)', 'More panels']);

    act(() => store.set(openPanelsAtom, []));
    expect(screen.queryByRole('button', { name: /^Environment/ })).not.toBeInTheDocument();
  });

  it('keeps a panel in the rail when asked to, across reloads, until it is unticked', () => {
    render(<LeftRail />);
    const keep = () => within(screen.getByRole('menu', { name: 'More panels' }))
      .getByRole('menuitemcheckbox', { name: 'Keep Cloud compute in the rail' });
    openMore();
    expect(keep()).toHaveAttribute('aria-checked', 'false');

    fireEvent.click(keep());
    // The menu stays open, so several can be chosen.
    expect(keep()).toHaveAttribute('aria-checked', 'true');
    expect(JSON.parse(localStorage.getItem('bionodulo.rail.pinned')!)).toEqual(['compute']);
    const pinned = screen.getByRole('button', { name: 'Cloud compute' });
    expect(pinned).not.toHaveClass('active');
    fireEvent.click(pinned);
    expect(commands.services.togglePanel).toHaveBeenCalledExactlyOnceWith('compute');

    // What a reload reads.
    const fresh = createStore();
    onTestFinished(fresh.sub(railPinnedAtom, () => undefined));
    expect(fresh.get(railPinnedAtom)).toEqual(['compute']);

    fireEvent.click(keep());
    expect(keep()).toHaveAttribute('aria-checked', 'false');
    expect(JSON.parse(localStorage.getItem('bionodulo.rail.pinned')!)).toEqual([]);
    expect(screen.queryByRole('button', { name: 'Cloud compute' })).not.toBeInTheDocument();
  });

  it('reads nothing from a stored value that is not a list of ids', () => {
    localStorage.setItem('bionodulo.rail.pinned', JSON.stringify({ compute: true }));
    const broken = createStore();
    onTestFinished(broken.sub(railPinnedAtom, () => undefined));
    expect(broken.get(railPinnedAtom)).toEqual([]);

    localStorage.setItem('bionodulo.rail.pinned', JSON.stringify(['compute', 7, null]));
    const mixed = createStore();
    onTestFinished(mixed.sub(railPinnedAtom, () => undefined));
    expect(mixed.get(railPinnedAtom)).toEqual(['compute']);
  });
});
