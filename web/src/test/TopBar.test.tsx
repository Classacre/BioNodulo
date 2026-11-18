import { act, fireEvent, render, screen } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cloudAccountAtom, cloudConfigAtom, type CloudConfig } from '../state/appAtoms';
import { openPanelsAtom, railTabAtom } from '../state/layoutAtoms';
import { setRuns } from '../state/runs';
import type { RunRecord } from '../types';
import { installTestCommands, type TestCommands } from './helpers/commands';

const store = getDefaultStore();

function queued(count: number): RunRecord[] {
  return Array.from({ length: count }, (_, index) => ({
    run_id: `run-${index}`, status: 'pending', workflow_name: 'Flow', node_statuses: [], start_time: '2026-11-18T00:00:00Z',
  }) as unknown as RunRecord);
}

describe('TopBar i18n', () => {
  let commands: TestCommands;

  beforeEach(() => {
    commands = installTestCommands();
  });

  afterEach(() => {
    commands.dispose();
    setRuns([]);
    store.set(openPanelsAtom, []);
    store.set(railTabAtom, null);
    store.set(cloudConfigAtom, null);
    store.set(cloudAccountAtom, null);
  });

  it('renders run controls and validation labels from the active locale', async () => {
    const { default: TopBar } = await import('../components/layout/TopBar');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');
    setRuns(queued(3));

    render(
      <TopBar
        validationValid={false}
        validationErrors={['missing input', 'missing output']}
        queueMode="change"
        onQueueModeChange={() => undefined}
      />,
    );

    expect(screen.getByText('2 incidencias')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Cola: 3' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Ejecutar flujo de trabajo/ })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Ejecutar workflow/ })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Exportar flujo de trabajo/ })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Exportar workflow/ })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Opciones de ejecución' })).toHaveAttribute(
      'title',
      'Opciones de ejecución - lote 1, Al cambiar',
    );

    fireEvent.click(screen.getByRole('button', { name: 'Opciones de ejecución' }));

    expect(screen.getByText('Cantidad de lotes')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Disminuir cantidad de lotes' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Aumentar cantidad de lotes' })).toBeInTheDocument();
    expect(screen.getByText(/Modo de cola/)).toBeInTheDocument();
    expect(screen.getByRole('menuitemradio', { name: /Manual/ })).toBeInTheDocument();
    expect(screen.getByRole('menuitemradio', { name: /Al cambiar/ })).toBeInTheDocument();
    expect(screen.getByRole('menuitemradio', { name: /Instantáneo/ })).toBeInTheDocument();
    expect(screen.getByText('Punto de control de reanudación')).toBeInTheDocument();
    expect(screen.getByText('Sin punto de control seleccionado')).toBeInTheDocument();
    expect(screen.getByRole('menuitem', { name: /Elegir punto de control/ })).toBeInTheDocument();
    expect(screen.queryByText(/Checkpoint/)).not.toBeInTheDocument();
    expect(screen.queryByText(/checkpoint/)).not.toBeInTheDocument();
    expect(screen.getByRole('menuitem', { name: /Lote desde hoja/ })).toBeInTheDocument();
  });

  it('runs the workflow and toggles the runs drawer through their commands', async () => {
    const { default: TopBar } = await import('../components/layout/TopBar');
    const { setKeybinding } = await import('../state/keybindings');

    setRuns(queued(2));
    render(<TopBar validationValid validationErrors={[]} />);

    const run = screen.getByRole('button', { name: 'Run workflow (Ctrl+R)' });
    fireEvent.click(run);
    expect(commands.services.runWorkflow).toHaveBeenCalledOnce();

    fireEvent.click(screen.getByRole('button', { name: 'Queue: 2' }));
    expect(commands.services.toggleRunsDrawer).toHaveBeenCalledOnce();
    expect(commands.services.toggleConsole).not.toHaveBeenCalled();

    // The label follows the binding table, not a constant.
    act(() => setKeybinding('workflow.run', 'Ctrl+Enter'));
    expect(run).toHaveAccessibleName('Run workflow (Ctrl+Enter)');

    // The count is the queue's own: a run finishing changes it without the app.
    act(() => setRuns(queued(1)));
    expect(screen.getByRole('button', { name: 'Queue: 1' })).toBeInTheDocument();
  });

  it('opens the AI assistant and the export dialog through their commands', async () => {
    const { default: TopBar } = await import('../components/layout/TopBar');
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');

    render(<TopBar validationValid validationErrors={[]} />);

    fireEvent.click(screen.getByRole('button', { name: 'Open AI assistant (Ctrl+Shift+A)' }));
    expect(commands.services.openAI).toHaveBeenCalledOnce();
    fireEvent.click(screen.getByRole('button', { name: 'Export workflow (Ctrl+E)' }));
    expect(commands.services.openDialog).toHaveBeenCalledExactlyOnceWith('export');
  });

  it('disables Run whenever the run command may not run: a view-only guest or a run in flight', async () => {
    const { default: TopBar } = await import('../components/layout/TopBar');
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');

    render(<TopBar validationValid validationErrors={[]} />);
    const run = screen.getByRole('button', { name: /^Run workflow/ });
    expect(run).toBeEnabled();

    act(() => commands.setContext({ readOnlyViewer: true }));
    expect(run).toBeDisabled();
    act(() => commands.setContext({ readOnlyViewer: false, isRunning: true }));
    expect(run).toBeDisabled();
  });

  it('shows the cloud account and its credits only in cloud mode with a signed-in user', async () => {
    const { default: TopBar } = await import('../components/layout/TopBar');
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    const config = {
      cloudMode: true, editorMode: false, user: { id: 'u1', name: 'Ada', email: 'ada@example.org' },
      credits: { remaining: 40, total: 500 }, accountUrl: 'https://cloud.example.org',
    } as unknown as CloudConfig;

    const { container } = render(<TopBar validationValid validationErrors={[]} />);
    expect(container.querySelector('.cloud-account')).toBeNull();

    act(() => store.set(cloudConfigAtom, config));
    expect(screen.getByText('Ada')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /40 credits/ })).toHaveAttribute('href', 'https://cloud.example.org/dashboard/billing');

    // The billing poller's balance wins over the one /api/config started with.
    act(() => store.set(cloudAccountAtom, { plan: 'pro', credits: { remaining: 12, total: 500 } }));
    expect(screen.getByRole('link', { name: /12 credits/ })).toBeInTheDocument();

    act(() => store.set(cloudConfigAtom, { ...config, user: null } as unknown as CloudConfig));
    expect(container.querySelector('.cloud-account')).toBeNull();
  });

  it('exposes dry-run preview and resume checkpoint controls from the run menu', async () => {
    const { default: TopBar } = await import('../components/layout/TopBar');
    const { setLanguage } = await import('../i18n');
    const onDryRunPreviewChange = vi.fn();
    const onResumeCheckpointClear = vi.fn();

    await setLanguage('en');

    render(
      <TopBar
        validationValid
        validationErrors={[]}
        queueMode="manual"
        onQueueModeChange={() => undefined}
        dryRunPreview={false}
        onDryRunPreviewChange={onDryRunPreviewChange}
        resumeCheckpointLabel="run-42 / align_reads"
        onResumeCheckpointClear={onResumeCheckpointClear}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Run options' }));

    const dryRunItem = screen.getByRole('menuitemcheckbox', { name: /Dry run preview/ });
    expect(dryRunItem).toHaveAttribute('aria-checked', 'false');

    fireEvent.click(dryRunItem);
    expect(onDryRunPreviewChange).toHaveBeenCalledWith(true);

    expect(screen.getByText('Resume checkpoint')).toBeInTheDocument();
    expect(screen.getByText('run-42 / align_reads')).toBeInTheDocument();

    // Choosing a checkpoint opens the runtime artifacts panel, where they are listed.
    fireEvent.click(screen.getByRole('menuitem', { name: /Choose checkpoint/ }));
    expect(store.get(railTabAtom)).toBe('runtimeArtifacts');
    expect(store.get(openPanelsAtom)).toEqual(['runtimeArtifacts']);

    fireEvent.click(screen.getByRole('button', { name: 'Run options' }));
    fireEvent.click(screen.getByRole('menuitem', { name: /Clear resume checkpoint/ }));
    expect(onResumeCheckpointClear).toHaveBeenCalledTimes(1);
  });

  it('opens run options with ArrowDown and focuses the first enabled menu control', async () => {
    const { default: TopBar } = await import('../components/layout/TopBar');
    const { setLanguage } = await import('../i18n');

    await setLanguage('en');

    render(
      <TopBar
        validationValid
        validationErrors={[]}
        queueMode="manual"
        onQueueModeChange={() => undefined}
      />,
    );

    const toggle = screen.getByRole('button', { name: 'Run options' });
    toggle.focus();

    fireEvent.keyDown(toggle, { key: 'ArrowDown' });

    expect(screen.getByRole('menu')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Increase batch count' })).toHaveFocus();
  });

  it('moves focus through open run options with arrow and home/end keys', async () => {
    const { default: TopBar } = await import('../components/layout/TopBar');
    const { setLanguage } = await import('../i18n');

    await setLanguage('en');

    render(
      <TopBar
        validationValid
        validationErrors={[]}
        queueMode="manual"
        onQueueModeChange={() => undefined}
        onDryRunPreviewChange={() => undefined}
      />,
    );

    const toggle = screen.getByRole('button', { name: 'Run options' });
    toggle.focus();
    fireEvent.keyDown(toggle, { key: 'ArrowDown' });

    const firstControl = screen.getByRole('button', { name: 'Increase batch count' });
    const dryRunItem = screen.getByRole('menuitemcheckbox', { name: /Dry run preview/ });
    const lastControl = screen.getByRole('menuitem', { name: /Batch from sheet/ });

    expect(firstControl).toHaveFocus();

    fireEvent.keyDown(firstControl, { key: 'ArrowDown' });
    expect(dryRunItem).toHaveFocus();

    fireEvent.keyDown(dryRunItem, { key: 'ArrowUp' });
    expect(firstControl).toHaveFocus();

    fireEvent.keyDown(firstControl, { key: 'End' });
    expect(lastControl).toHaveFocus();

    fireEvent.keyDown(lastControl, { key: 'Home' });
    expect(firstControl).toHaveFocus();
  });

  it('closes run options with Escape and restores focus to the toggle', async () => {
    const { default: TopBar } = await import('../components/layout/TopBar');
    const { setLanguage } = await import('../i18n');

    await setLanguage('en');

    render(
      <TopBar
        validationValid
        validationErrors={[]}
        queueMode="manual"
        onQueueModeChange={() => undefined}
        onDryRunPreviewChange={() => undefined}
      />,
    );

    const toggle = screen.getByRole('button', { name: 'Run options' });
    fireEvent.click(toggle);

    const dryRunItem = screen.getByRole('menuitemcheckbox', { name: /Dry run preview/ });
    dryRunItem.focus();

    fireEvent.keyDown(document, { key: 'Escape' });

    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(toggle).toHaveFocus();
  });
});
