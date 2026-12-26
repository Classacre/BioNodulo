import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import WorkflowTabs, { type WorkflowTab } from '../components/layout/WorkflowTabs';
import { SAVED, SAVING_MARK_DELAY_MS, type TabSave } from '../features/workflow/saveState';
import { setLanguage } from '../i18n';
import { collabUnansweredAtom } from '../state/collabSession';
import { installTestCommands } from './helpers/commands';

beforeEach(async () => {
  vi.stubGlobal('ResizeObserver', class ResizeObserver {
    observe() {}
    unobserve() {}
    disconnect() {}
  });
  await setLanguage('en');
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const tab = (id: string, name = id, save: TabSave = SAVED): WorkflowTab => ({ id, name, save });

function renderTabs(tabs: WorkflowTab[], active = 0) {
  const handlers = {
    onChange: vi.fn(), onClose: vi.fn(), onCloseMany: vi.fn(), onAdd: vi.fn(), onRename: vi.fn(), onDuplicate: vi.fn(),
  };
  const view = render(<WorkflowTabs tabs={tabs} active={active} {...handlers} />);
  return { ...view, ...handlers };
}

describe('WorkflowTabs i18n', () => {
  it('renders fallback names, actions, and context menu labels from the active locale', async () => {
    await setLanguage('es');
    renderTabs([tab('wf-untitled', 'Untitled', { state: 'error', where: 'local' }), tab('wf-rna', 'RNA workflow')]);

    expect(screen.getByRole('tab', { name: 'Sin título' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Sin título' })).toHaveAccessibleDescription(/^Sin guardar: este equipo no pudo almacenarlo/);
    expect(screen.getByRole('button', { name: 'Nueva pestaña de flujo de trabajo' })).toHaveAttribute('title', 'Nuevo flujo de trabajo');

    fireEvent.contextMenu(screen.getByText('RNA workflow'));
    // The menu loads on first use.
    const menu = await screen.findByRole('menu', { name: 'Acciones de RNA workflow' });
    for (const name of ['Renombrar', 'Duplicar', 'Cerrar pestaña', 'Cerrar pestañas a la izquierda', 'Cerrar pestañas a la derecha', 'Cerrar otras pestañas']) {
      expect(within(menu).getByRole('menuitem', { name: new RegExp(`^${name}($|F2)`) })).toBeInTheDocument();
    }
  });

  it('opens the versions of the workflow whose menu it is, which comes on screen first', async () => {
    const order: string[] = [];
    const commands = installTestCommands({ services: { openDialog: dialog => { order.push(`open ${dialog}`); } } });
    try {
      const { onChange } = renderTabs([tab('wf-dna', 'DNA workflow'), tab('wf-rna', 'RNA workflow')]);
      onChange.mockImplementation((index: number) => { order.push(`show ${index}`); });
      fireEvent.contextMenu(screen.getByText('RNA workflow'));
      fireEvent.click(within(await screen.findByRole('menu')).getByRole('menuitem', { name: 'Versions' }));
      expect(order).toEqual(['show 1', 'open versions']);
    } finally {
      commands.dispose();
    }
  });

  it('keeps the scroll buttons and "+" beside the scrolling strip, so they never cover a tab', () => {
    // jsdom lays nothing out: the strip is told it has more tabs than it shows.
    const scrollWidth = vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockReturnValue(2000);
    const clientWidth = vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(600);
    try {
      const { container } = renderTabs(Array.from({ length: 12 }, (_, index) => tab(`wf-${index}`, `Workflow ${index}`)));
      const bar = container.querySelector('.workflow-tabs')!;
      const strip = bar.querySelector('.workflow-tabs-strip')!;
      // Only the tabs scroll.
      expect(strip.querySelectorAll('.wf-tab')).toHaveLength(12);
      expect(strip.querySelector('.wf-tab-scroll, .wf-tab-add')).toBeNull();
      const scrollRight = screen.getByRole('button', { name: 'Scroll tabs right' });
      const add = screen.getByRole('button', { name: 'New workflow tab' });
      expect(scrollRight.parentElement).toBe(bar);
      expect(add.parentElement).toBe(bar);
      // In reading order: the strip, the scroll button, then "+".
      expect([...bar.children].filter(child => child === strip || child === scrollRight || child === add)).toEqual([strip, scrollRight, add]);
      expect(scrollRight).not.toHaveAttribute('style');
    } finally {
      scrollWidth.mockRestore();
      clientWidth.mockRestore();
    }
  });
});

describe('WorkflowTabs for the keyboard', () => {
  it('is a tab list whose tabs have their close button beside them, not inside', () => {
    renderTabs([tab('a', 'Alpha'), tab('b', 'Beta')], 1);
    const list = screen.getByRole('tablist', { name: 'Open workflows' });
    const tabs = within(list).getAllByRole('tab');
    expect(tabs.map(element => element.textContent)).toEqual(['Alpha', 'Beta']);
    expect(tabs.map(element => element.getAttribute('aria-selected'))).toEqual(['false', 'true']);
    // One stop of the Tab key: the open tab.
    expect(tabs.map(element => element.tabIndex)).toEqual([-1, 0]);
    const close = screen.getByRole('button', { name: 'Close Alpha' });
    expect(tabs[0].contains(close)).toBe(false);
    expect(close.parentElement).toBe(tabs[0].parentElement);
  });

  it('moves between tabs with the arrow keys, opens one with Enter or Space, renames with F2 and closes with Delete', () => {
    const { onChange, onClose, onRename } = renderTabs([tab('a', 'Alpha'), tab('b', 'Beta'), tab('c', 'Gamma')]);
    const [alpha, beta, gamma] = screen.getAllByRole('tab');
    alpha.focus();
    fireEvent.keyDown(alpha, { key: 'ArrowRight' });
    expect(beta).toHaveFocus();
    expect(beta.tabIndex).toBe(0);
    fireEvent.keyDown(beta, { key: 'ArrowLeft' });
    fireEvent.keyDown(alpha, { key: 'ArrowLeft' });
    expect(gamma).toHaveFocus();
    fireEvent.keyDown(gamma, { key: 'Enter' });
    expect(onChange).toHaveBeenLastCalledWith(2);
    fireEvent.keyDown(gamma, { key: ' ' });
    expect(onChange).toHaveBeenCalledTimes(2);

    // The keys are the tab's: they do not reach the editor's shortcuts.
    const outside = vi.fn();
    window.addEventListener('keydown', outside);
    try {
      fireEvent.keyDown(gamma, { key: 'Delete' });
      expect(onClose).toHaveBeenCalledExactlyOnceWith(2);
      fireEvent.keyDown(gamma, { key: 'F2' });
      expect(outside).not.toHaveBeenCalled();
    } finally {
      window.removeEventListener('keydown', outside);
    }
    const input = screen.getByRole('textbox', { name: 'Rename' });
    expect(input).toHaveFocus();
    fireEvent.change(input, { target: { value: 'Renamed' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(onRename).toHaveBeenCalledExactlyOnceWith(2, 'Renamed');
  });

  it('keeps the last tab, and Delete on it still does not reach the editor (it would delete the selected nodes)', () => {
    const { onClose } = renderTabs([tab('a', 'Alpha')]);
    const outside = vi.fn();
    window.addEventListener('keydown', outside);
    try {
      fireEvent.keyDown(screen.getByRole('tab', { name: 'Alpha' }), { key: 'Delete' });
    } finally {
      window.removeEventListener('keydown', outside);
    }
    expect(onClose).not.toHaveBeenCalled();
    expect(outside).not.toHaveBeenCalled();
    expect(screen.queryByRole('button', { name: 'Close Alpha' })).not.toBeInTheDocument();
  });

  it('closes with a middle click, and opens its menu below it from the menu key; Escape closes the menu', async () => {
    const { onClose } = renderTabs([tab('a', 'Alpha'), tab('b', 'Beta')]);
    fireEvent.mouseDown(screen.getByText('Beta'), { button: 1 });
    expect(onClose).toHaveBeenCalledExactlyOnceWith(1);

    const alpha = screen.getByRole('tab', { name: 'Alpha' });
    fireEvent.keyDown(alpha, { key: 'ContextMenu' });
    const menu = await screen.findByRole('menu', { name: 'Actions for Alpha' });
    // There is nothing to the left of the first tab.
    expect(within(menu).getByRole('menuitem', { name: 'Close tabs to left' })).toBeDisabled();
    fireEvent.keyDown(menu, { key: 'Escape' });
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
  });
});

describe('dragging over the tabs', () => {
  const dataTransfer = () => ({ effectAllowed: 'all', dropEffect: 'none', setDragImage: vi.fn(), types: [] as string[] });

  it('reorders with a tab of the strip', () => {
    const onReorder = vi.fn();
    render(<WorkflowTabs tabs={[tab('a', 'Alpha'), tab('b', 'Beta')]} active={0} onChange={vi.fn()} onClose={vi.fn()} onCloseMany={vi.fn()} onAdd={vi.fn()} onReorder={onReorder} />);
    const [alpha, beta] = ['Alpha', 'Beta'].map(name => screen.getByText(name).closest('.wf-tab')!);
    fireEvent.dragStart(alpha, { dataTransfer: dataTransfer() });
    // false: the event was taken.
    expect(fireEvent.dragOver(alpha, { dataTransfer: dataTransfer() })).toBe(false);
    expect(fireEvent.dragOver(beta, { dataTransfer: dataTransfer() })).toBe(false);
    expect(beta).toHaveClass('drag-over');
    expect(fireEvent.drop(beta, { dataTransfer: dataTransfer() })).toBe(false);
    expect(onReorder).toHaveBeenCalledExactlyOnceWith(0, 1);
    expect(beta).not.toHaveClass('drag-over');
  });

  it('takes nothing else, such as a file from the desktop', () => {
    const onReorder = vi.fn();
    render(<WorkflowTabs tabs={[tab('a', 'Alpha'), tab('b', 'Beta')]} active={0} onChange={vi.fn()} onClose={vi.fn()} onCloseMany={vi.fn()} onAdd={vi.fn()} onReorder={onReorder} />);
    const beta = screen.getByText('Beta').closest('.wf-tab')!;
    const file = { ...dataTransfer(), types: ['Files'] };
    expect(fireEvent.dragOver(beta, { dataTransfer: file })).toBe(true);
    expect(beta).not.toHaveClass('drag-over');
    expect(fireEvent.drop(beta, { dataTransfer: file })).toBe(true);
    expect(onReorder).not.toHaveBeenCalled();
  });
});

describe('WorkflowTabs save marks', () => {
  it('marks only a tab whose work needs the person, and says why', () => {
    renderTabs([
      tab('a', 'Stored'),
      tab('b', 'Refused', { state: 'error', where: 'local' }),
      tab('c', 'Overtaken', { state: 'conflict', where: 'cloud' }),
      tab('d', 'Waiting', { state: 'pending', where: 'local' }),
    ]);
    const marked = (name: string) => screen.getByRole('tab', { name }).querySelector('.wf-tab-dirty');
    expect(marked('Stored')).toBeNull();
    expect(marked('Waiting')).toBeNull();
    expect(marked('Refused')).not.toBeNull();
    expect(marked('Overtaken')).not.toBeNull();
    expect(screen.getByText('Refused').closest('.wf-tab')).toHaveAttribute('title', expect.stringContaining('this computer refused to store it'));
    expect(screen.getByText('Overtaken').closest('.wf-tab')).toHaveAttribute('title', expect.stringContaining('someone else saved a newer version'));
  });

  it('marks a tab that only shows an older version with a ring, and every tab whose work needs the person with the dot', () => {
    renderTabs([
      tab('a', 'Behind', { state: 'stale', where: 'local' }),
      tab('b', 'Overtaken here', { state: 'conflict', where: 'local' }),
      tab('c', 'Refused', { state: 'error', where: 'local' }),
      tab('d', 'Deleted', { state: 'gone', where: 'cloud' }),
      tab('e', 'Signed out', { state: 'signedOut', where: 'cloud' }),
    ]);
    const mark = (name: string) => screen.getByRole('tab', { name }).querySelector('.wf-tab-dirty');
    expect(mark('Behind')).toHaveClass('is-behind');
    for (const name of ['Overtaken here', 'Refused', 'Deleted', 'Signed out']) {
      expect(mark(name)).not.toBeNull();
      expect(mark(name)).not.toHaveClass('is-behind');
    }
  });

  it('marks a tab whose room waits for an answer, also when it is not the tab on screen', () => {
    getDefaultStore().set(collabUnansweredAtom, ['b']);
    try {
      renderTabs([tab('a', 'Open one'), tab('b', 'Asked about')], 0);
      const asked = screen.getByRole('tab', { name: 'Asked about' });
      expect(asked.querySelector('.wf-tab-question')).not.toBeNull();
      expect(asked).toHaveAccessibleDescription('Answer needed');
      expect(asked.closest('.wf-tab')).toHaveAttribute('title', expect.stringContaining('Answer needed'));
      expect(screen.getByRole('tab', { name: 'Open one' }).querySelector('.wf-tab-question')).toBeNull();
    } finally {
      getDefaultStore().set(collabUnansweredAtom, []);
    }
  });

  it('says where a stored tab is and since when', () => {
    const savedAt = new Date(2026, 10, 25, 14, 3).getTime();
    vi.useFakeTimers({ now: savedAt + 60_000, toFake: ['Date'] });
    renderTabs([tab('a', 'Local', { state: 'saved', where: 'local', savedAt }), tab('b', 'Cloud', { state: 'saved', where: 'cloud' })]);
    expect(screen.getByText('Local').closest('.wf-tab')!.getAttribute('title')).toMatch(/^Local\nSaved on this computer · 2:03\sPM$/);
    expect(screen.getByText('Cloud').closest('.wf-tab')).toHaveAttribute('title', 'Cloud\nSaved to cloud');
  });

  it('shows a quiet mark for a save only once it has taken longer than 400 ms', () => {
    vi.useFakeTimers();
    const tabs = [tab('a', 'Alpha', { state: 'saving', where: 'cloud' })];
    const { rerender } = renderTabs(tabs);
    const alpha = screen.getByRole('tab', { name: 'Alpha' });
    expect(alpha.querySelector('.wf-tab-saving')).toBeNull();
    act(() => { vi.advanceTimersByTime(SAVING_MARK_DELAY_MS - 1); });
    expect(alpha.querySelector('.wf-tab-saving')).toBeNull();
    act(() => { vi.advanceTimersByTime(1); });
    expect(alpha.querySelector('.wf-tab-saving')).not.toBeNull();
    rerender(<WorkflowTabs tabs={[tab('a', 'Alpha')]} active={0} onChange={vi.fn()} onClose={vi.fn()} onCloseMany={vi.fn()} onAdd={vi.fn()} />);
    expect(screen.getByRole('tab', { name: 'Alpha' }).querySelector('.wf-tab-saving')).toBeNull();
  });

  it('offers the ways out of a cloud conflict and a deleted row in the tab menu, as commands for that tab', async () => {
    const commands = installTestCommands({ editorMode: true });
    try {
      renderTabs([tab('a', 'Overtaken', { state: 'conflict', where: 'cloud' }), tab('b', 'Deleted', { state: 'gone', where: 'cloud' })]);
      fireEvent.contextMenu(screen.getByText('Overtaken'));
      let menu = await screen.findByRole('menu', { name: 'Actions for Overtaken' });
      fireEvent.click(within(menu).getByRole('menuitem', { name: 'Load latest' }));
      expect(commands.services.loadLatest).toHaveBeenCalledExactlyOnceWith('a');
      fireEvent.contextMenu(screen.getByText('Deleted'));
      menu = await screen.findByRole('menu', { name: 'Actions for Deleted' });
      expect(within(menu).queryByRole('menuitem', { name: 'Load latest' })).not.toBeInTheDocument();
      fireEvent.click(within(menu).getByRole('menuitem', { name: 'Save mine as a copy' }));
      expect(commands.services.saveMineAsCopy).toHaveBeenCalledExactlyOnceWith('b');
    } finally {
      commands.dispose();
    }
  });

  it('offers a copy of a tab this computer could not store', async () => {
    const commands = installTestCommands();
    try {
      renderTabs([tab('a', 'Refused', { state: 'error', where: 'local' }), tab('b', 'Other')]);
      fireEvent.contextMenu(screen.getByText('Refused'));
      fireEvent.click(within(await screen.findByRole('menu')).getByRole('menuitem', { name: /^Save a copy…/ }));
      expect(commands.services.saveCopy).toHaveBeenCalledExactlyOnceWith('a');
    } finally {
      commands.dispose();
    }
  });
});
