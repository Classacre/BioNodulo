import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { KeyboardShortcutsModal } from '../components/ui/KeyboardShortcutsModal';
import { setLanguage } from '../i18n';
import { getKeybindingsSnapshot, setKeybinding } from '../state/keybindings';
import { installTestCommands, type TestCommands } from './helpers/commands';

function shortcutRow(label: string): HTMLElement {
  const row = screen.getByText(label).closest<HTMLElement>('.bn-ui-shortcut-row');
  if (!row) throw new Error(`no shortcut row for "${label}"`);
  return row;
}

function bindingOf(id: string): string | undefined {
  return getKeybindingsSnapshot().find(record => record.id === id)?.binding;
}

describe('KeyboardShortcutsModal', () => {
  let commands: TestCommands;

  beforeEach(() => {
    commands = installTestCommands();
  });

  afterEach(() => {
    commands.dispose();
  });

  it('renders command titles and group headings from the active locale and filters by localized text', async () => {
    await setLanguage('es');

    render(<KeyboardShortcutsModal open onOpenChange={() => undefined} />);

    expect(screen.getByText('Abrir paleta de comandos')).toBeInTheDocument();
    expect(screen.queryByText('Open command palette')).not.toBeInTheDocument();
    expect(screen.getByText('Flujo de trabajo')).toHaveClass('bn-ui-shortcut-section-title');
    expect(screen.queryByText('Workflow')).not.toBeInTheDocument();
    expect(screen.getByText('Ejecutar flujo de trabajo')).toBeInTheDocument();
    expect(screen.queryByText('Ejecutar workflow')).not.toBeInTheDocument();

    fireEvent.change(screen.getByRole('textbox'), {
      target: { value: 'Agrupar sel' },
    });

    expect(screen.getByText('Agrupar selección')).toBeInTheDocument();
    expect(screen.queryByText('Abrir paleta de comandos')).not.toBeInTheDocument();
  });

  it('renders shortcut modal shell controls and conflict summary from the active locale', async () => {
    await setLanguage('es');
    setKeybinding('workflow.run', 'Ctrl+K');

    render(<KeyboardShortcutsModal open onOpenChange={() => undefined} />);

    expect(screen.getByRole('textbox', { name: 'Buscar atajos de teclado' })).toHaveAttribute(
      'placeholder',
      'Buscar atajos...',
    );
    expect(screen.getByRole('button', { name: 'Restablecer todo' })).toBeInTheDocument();
    expect(screen.getByText('1 conflicto de atajo detectado')).toBeInTheDocument();
    expect(within(shortcutRow('Ejecutar flujo de trabajo')).getByText('Conflicto')).toBeInTheDocument();
    expect(within(shortcutRow('Abrir paleta de comandos')).getByText('Conflicto')).toBeInTheDocument();
  });

  it('has no conflict among the default bindings', () => {
    render(<KeyboardShortcutsModal open onOpenChange={() => undefined} />);

    expect(screen.queryByText(/shortcut conflicts? detected/)).not.toBeInTheDocument();
  });

  it('renders unassigned shortcut fallback from the active locale', async () => {
    await setLanguage('es');
    setKeybinding('workflow.export', '');

    render(<KeyboardShortcutsModal open onOpenChange={() => undefined} />);

    const row = shortcutRow('Exportar flujo de trabajo');
    expect(within(row).getByText('Sin atajo asignado')).toBeInTheDocument();
    expect(screen.queryByText('-')).not.toBeInTheDocument();
  });

  it('renders shortcut scopes from the active locale', async () => {
    await setLanguage('es');

    render(<KeyboardShortcutsModal open onOpenChange={() => undefined} />);

    expect(shortcutRow('Abrir paleta de comandos')).toHaveTextContent('Global');
    expect(shortcutRow('Agrupar selección')).toHaveTextContent('Solo lienzo');
  });

  it('lists every command of this editor, bound or not', () => {
    render(<KeyboardShortcutsModal open onOpenChange={() => undefined} />);

    // A command that ships without a binding can be given one here.
    expect(within(shortcutRow('Toggle runs drawer')).getByText('No shortcut assigned')).toBeInTheDocument();
    expect(shortcutRow('Group selection')).toHaveTextContent('CtrlG');
    expect(shortcutRow('Exit subgraph')).toHaveTextContent('Escape');
  });

  it('records a new binding for a command and resets it', () => {
    render(<KeyboardShortcutsModal open onOpenChange={() => undefined} />);
    const row = shortcutRow('Group selection');

    fireEvent.click(within(row).getByRole('button', { name: 'Ctrl+G' }));
    expect(within(row).getByText('Press keys...')).toBeInTheDocument();
    fireEvent.keyDown(window, { key: 'j', code: 'KeyJ', ctrlKey: true, shiftKey: true });

    expect(bindingOf('canvas.group')).toBe('Ctrl+Shift+J');
    expect(within(row).getByLabelText('Ctrl+Shift+J')).toBeInTheDocument();
    // Recording a binding is not pressing it.
    expect(commands.services.undo).not.toHaveBeenCalled();

    fireEvent.click(within(row).getByRole('button', { name: 'Reset' }));
    expect(bindingOf('canvas.group')).toBe('Ctrl+G');
  });

  it('leaves out the commands this editor does not have', () => {
    render(<KeyboardShortcutsModal open onOpenChange={() => undefined} />);
    expect(screen.getByText('Open environments')).toBeInTheDocument();
    expect(screen.getByText('Run selected nodes')).toBeInTheDocument();

    act(() => commands.setContext({ editorMode: true }));

    expect(screen.queryByText('Open environments')).not.toBeInTheDocument();
    expect(screen.queryByText('Run selected nodes')).not.toBeInTheDocument();
    expect(screen.getByText('Open workspace')).toBeInTheDocument();
  });

  it('does not count a hidden command as a conflict', () => {
    // Ctrl+4 belongs to the environment panel, which the cloud editor lacks.
    setKeybinding('workflow.export', 'Ctrl+4');
    render(<KeyboardShortcutsModal open onOpenChange={() => undefined} />);
    expect(screen.getByText('1 shortcut conflict detected')).toBeInTheDocument();

    act(() => commands.setContext({ editorMode: true }));

    expect(screen.queryByText(/shortcut conflicts? detected/)).not.toBeInTheDocument();
  });
});
