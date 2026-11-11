import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { Provider } from 'jotai';
import LeftRail from '../components/layout/LeftRail';
import { setLanguage } from '../i18n';
import { setKeybinding } from '../state/keybindings';
import { installTestCommands, type TestCommands } from './helpers/commands';

describe('LeftRail', () => {
  let commands: TestCommands;

  beforeEach(() => {
    commands = installTestCommands();
  });

  afterEach(() => {
    commands.dispose();
  });

  it('renders built-in rail labels from the active locale', async () => {
    await setLanguage('es');

    render(
      <Provider>
        <LeftRail active={null} />
      </Provider>,
    );

    expect(screen.getByRole('button', { name: 'Espacio de trabajo (Ctrl+1)' })).toHaveAttribute(
      'title',
      'Espacio de trabajo (Ctrl+1)',
    );
    expect(screen.getByRole('button', { name: 'Nodos (Ctrl+2)' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Inspector' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Plantillas (Ctrl+3)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Entorno (Ctrl+4)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Artefactos runtime' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^HPC/ })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Ayuda y wiki (Ctrl+6)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Consola (Ctrl+7)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Ajustes (Ctrl+,)' })).toBeInTheDocument();
  });

  it('runs the command behind each button', () => {
    render(
      <Provider>
        <LeftRail active={null} />
      </Provider>,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Templates (Ctrl+3)' }));
    expect(commands.services.togglePanel).toHaveBeenCalledExactlyOnceWith('templates');

    fireEvent.click(screen.getByRole('button', { name: 'Console (Ctrl+7)' }));
    expect(commands.services.toggleConsole).toHaveBeenCalledOnce();
    expect(commands.services.toggleRunsDrawer).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Account' }));
    expect(commands.services.togglePanel).toHaveBeenLastCalledWith('user');
  });

  it('shows the binding in effect, and none once it is cleared', () => {
    render(
      <Provider>
        <LeftRail active={null} />
      </Provider>,
    );

    act(() => setKeybinding('rail.nodes', 'Alt+N'));
    expect(screen.getByRole('button', { name: 'Nodes (Alt+N)' })).toBeInTheDocument();

    act(() => setKeybinding('rail.nodes', ''));
    expect(screen.getByRole('button', { name: 'Nodes' })).toBeInTheDocument();
  });

  it('leaves out the host-only panels and their separator in the cloud editor', () => {
    const { container } = render(
      <Provider>
        <LeftRail active={null} />
      </Provider>,
    );
    expect(container.querySelectorAll('.rail-sep')).toHaveLength(3);

    act(() => commands.setContext({ editorMode: true }));

    expect(screen.queryByRole('button', { name: /^Environment/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Runtime artifacts/ })).not.toBeInTheDocument();
    expect(container.querySelectorAll('.rail-sep')).toHaveLength(2);
    expect(screen.getByRole('button', { name: 'Workspace (Ctrl+1)' })).toBeInTheDocument();
  });

  it('offers cloud compute only to a signed-in user', () => {
    render(
      <Provider>
        <LeftRail active={null} />
      </Provider>,
    );
    expect(screen.queryByRole('button', { name: /^Cloud compute/ })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Account' })).toBeInTheDocument();

    act(() => commands.setContext({ signedIn: true }));

    fireEvent.click(screen.getByRole('button', { name: /^Cloud compute/ }));
    expect(commands.services.togglePanel).toHaveBeenLastCalledWith('compute');
  });
});
