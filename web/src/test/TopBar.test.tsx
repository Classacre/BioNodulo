import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { installMcpRuntime, type McpCloudRuntime } from '../mcp/runtime';
import { cloudAccountAtom, cloudConfigAtom, type CloudConfig } from '../state/appAtoms';
import { rightDockAtom } from '../features/layout/dockLayout';
import { foreignContent } from '../features/runs/foreignContent';
import { queueModeAtom } from '../hooks/workflow/useQueueMode';
import type { CheckpointRecord } from '../hooks/workflow/useWorkflowRuntimeArtifacts';
import { collabRoomIdAtom } from '../state/collabSession';
import { openPanelsAtom } from '../state/layoutAtoms';
import { openWorkflowAtom } from '../state/openTab';
import { dryRunPreviewAtom, resumeCheckpointAtom } from '../state/runAtoms';
import { connectionStatusAtom, setRuns } from '../state/runs';
import type { QueueMode, RunRecord, Workflow } from '../types';
import { installTestCommands, type TestCommands } from './helpers/commands';

const store = getDefaultStore();
const OPEN: Workflow = { id: 'wf-open', version: '1', app: 'bionodulo', name: 'Open', description: '', nodes: [], edges: [] };

function queued(count: number): RunRecord[] {
  return Array.from({ length: count }, (_, index) => ({
    run_id: `run-${index}`, status: 'pending', workflow_name: 'Flow', node_statuses: [], start_time: '2026-11-18T00:00:00Z',
  }) as unknown as RunRecord);
}

/** What the top bar reads besides the runs: the queue mode, the dry run, the resume checkpoint and why the open tab is paused. */
interface Shown {
  queueMode?: QueueMode;
  dryRunPreview?: boolean;
  resumeCheckpoint?: string;
  pause?: 'foreign' | 'room';
}

function show({ queueMode = 'manual', dryRunPreview = false, resumeCheckpoint, pause }: Shown) {
  store.set(openWorkflowAtom, OPEN);
  store.set(queueModeAtom, queueMode);
  store.set(dryRunPreviewAtom, dryRunPreview);
  store.set(resumeCheckpointAtom, resumeCheckpoint ? { label: resumeCheckpoint, checkpoint: {} as CheckpointRecord } : null);
  store.set(collabRoomIdAtom, pause === 'room' ? OPEN.id! : null);
  if (pause === 'foreign') foreignContent.mark(OPEN.id!);
  else foreignContent.clear(OPEN.id!);
}

async function renderTopBar(shown: Shown = {}, language: 'en' | 'es' = 'en') {
  const { default: TopBar } = await import('../components/layout/TopBar');
  const { setLanguage } = await import('../i18n');
  await setLanguage(language);
  show(shown);
  return render(<TopBar />);
}

/** Opens the run menu and its More submenu. */
function openMore() {
  fireEvent.click(screen.getByRole('button', { name: 'Run options' }));
  fireEvent.click(screen.getByRole('menuitem', { name: /More/ }));
  return screen.getByRole('menu', { name: 'More' });
}

describe('TopBar', () => {
  let commands: TestCommands;

  beforeEach(() => {
    commands = installTestCommands();
  });

  afterEach(() => {
    commands.dispose();
    vi.useRealTimers();
    setRuns([]);
    store.set(openPanelsAtom, []);
    store.set(rightDockAtom, null);
    store.set(connectionStatusAtom, 'closed');
    store.set(cloudConfigAtom, null);
    store.set(cloudAccountAtom, null);
    show({});
    store.set(openWorkflowAtom, null);
  });

  it('renders run controls from the active locale', async () => {
    setRuns(queued(3));
    await renderTopBar({ queueMode: 'change' }, 'es');

    expect(screen.getByRole('button', { name: /Ejecutar flujo de trabajo/ })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Ejecutar workflow/ })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Exportar flujo de trabajo/ })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Exportar workflow/ })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Opciones de ejecución' })).toHaveAttribute(
      'title',
      'Opciones de ejecución - lote 1, Al cambiar',
    );
    expect(screen.getByTitle('Al cambiar está activo. Haz clic para cambiarlo.')).toHaveTextContent('Al cambiar');

    fireEvent.click(screen.getByRole('button', { name: 'Opciones de ejecución' }));

    expect(screen.getByText('Cantidad de lotes')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Disminuir cantidad de lotes' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Aumentar cantidad de lotes' })).toBeInTheDocument();
    expect(screen.getByRole('menuitem', { name: 'Historial (3 activas)' })).toHaveTextContent('Ctrl+Shift+`');
    fireEvent.click(screen.getByRole('menuitem', { name: /Más/ }));
    const more = screen.getByRole('menu', { name: 'Más' });
    expect(within(more).getByText(/Modo de cola/)).toBeInTheDocument();
    expect(within(more).getByRole('menuitemradio', { name: /Manual/ })).toBeInTheDocument();
    expect(within(more).getByRole('menuitemradio', { name: /Al cambiar/ })).toHaveAttribute('aria-checked', 'true');
    expect(within(more).getByRole('menuitemradio', { name: /Instantáneo/ })).toBeInTheDocument();
    expect(within(more).getByText('Punto de control de reanudación')).toBeInTheDocument();
    expect(within(more).getByText('Sin punto de control seleccionado')).toBeInTheDocument();
    expect(within(more).getByRole('menuitem', { name: /Elegir punto de control/ })).toBeInTheDocument();
    expect(screen.queryByText(/Checkpoint/)).not.toBeInTheDocument();
    expect(screen.queryByText(/checkpoint/)).not.toBeInTheDocument();
    expect(within(more).getByRole('menuitem', { name: /Lote desde hoja/ })).toBeInTheDocument();
  });

  it('runs the workflow and opens History from the run menu through their commands', async () => {
    const { setKeybinding } = await import('../state/keybindings');
    setRuns(queued(2));
    await renderTopBar();

    const run = screen.getByRole('button', { name: 'Run workflow (Ctrl+Enter)' });
    fireEvent.click(run);
    expect(commands.services.runWorkflow).toHaveBeenCalledOnce();

    // History is the last line of the menu beside Run, not a button of its own.
    expect(screen.queryByRole('button', { name: /^(Runs|History)/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Run options' }));
    const history = within(screen.getByRole('menu', { name: 'Run options' })).getAllByRole('menuitem').at(-1)!;
    expect(history).toHaveAccessibleName('History (2 active)');
    expect(history).toHaveAttribute('aria-keyshortcuts', 'Control+Shift+`');

    // The label follows the binding table, not a constant.
    act(() => setKeybinding('workflow.run', 'Alt+R'));
    expect(run).toHaveAccessibleName('Run workflow (Alt+R)');

    // The count is the run list's own: a run ending changes it without the app.
    act(() => setRuns(queued(1)));
    expect(history).toHaveAccessibleName('History (1 active)');
    act(() => setRuns([]));
    expect(history).toHaveAccessibleName('History');
    fireEvent.click(history);
    expect(commands.services.toggleRunsDrawer).toHaveBeenCalledOnce();
    expect(commands.services.toggleConsole).not.toHaveBeenCalled();
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
  });

  it('says neither "Queue" nor "Local"', async () => {
    await renderTopBar();
    expect(screen.queryByText(/Queue/)).not.toBeInTheDocument();
    expect(screen.queryByText('Local')).not.toBeInTheDocument();
  });

  it('opens the AI assistant and the export dialog through their commands', async () => {
    await renderTopBar();

    const assistant = screen.getByRole('button', { name: 'AI Assistant (Ctrl+Shift+A)' });
    expect(assistant).toHaveAttribute('aria-pressed', 'false');
    fireEvent.click(assistant);
    expect(commands.services.toggleAI).toHaveBeenCalledOnce();
    // A toggle: it shows whether the assistant is what the right side holds.
    act(() => store.set(rightDockAtom, 'ai'));
    expect(assistant).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(screen.getByRole('button', { name: 'Export workflow (Ctrl+E)' }));
    expect(commands.services.openDialog).toHaveBeenCalledExactlyOnceWith('export');
  });

  it('disables Run and the menu run actions whenever the run command may not run: a view-only guest or a run in flight', async () => {
    await renderTopBar();
    const run = screen.getByRole('button', { name: /^Run workflow/ });
    expect(run).toBeEnabled();

    act(() => commands.setContext({ readOnlyViewer: true }));
    expect(run).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Run options' }));
    expect(screen.getByRole('menuitem', { name: /Run on cloud/ })).toBeDisabled();
    expect(screen.getByRole('menuitem', { name: /Run selected nodes/ })).toBeDisabled();
    fireEvent.click(screen.getByRole('menuitem', { name: /More/ }));
    expect(screen.getByRole('menuitem', { name: /Batch from sheet/ })).toBeDisabled();
    fireEvent.keyDown(document, { key: 'Escape' });

    act(() => commands.setContext({ readOnlyViewer: false, submittingRun: true }));
    expect(run).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Run options' }));
    expect(screen.getByRole('menuitem', { name: /Run on cloud/ })).toBeDisabled();
    fireEvent.keyDown(document, { key: 'Escape' });

    act(() => commands.setContext({ submittingRun: false }));
    fireEvent.click(screen.getByRole('button', { name: 'Run options' }));
    fireEvent.click(screen.getByRole('menuitem', { name: /Run on cloud/ }));
    expect(commands.services.runOnCloud).toHaveBeenCalledOnce();
  });

  it('names the cloud user only inside an MCP host, and leaves the credits to the Cloud button', async () => {
    const config = {
      editorMode: true, user: { id: 'u1', name: 'Ada', email: 'ada@example.org' },
      team: { id: 't1', name: 'Lab' }, accountUrl: 'https://cloud.example.org',
    } as unknown as CloudConfig;
    const { container } = await renderTopBar();

    // The hosted editor names the account in the Account panel, not here.
    act(() => store.set(cloudConfigAtom, config));
    expect(container.querySelector('.cloud-account')).toBeNull();

    installMcpRuntime({} as McpCloudRuntime);
    try {
      act(() => store.set(cloudConfigAtom, { ...config }));
      expect(container.querySelector('.cloud-account')).toHaveTextContent(/^\s*Ada$/);

      act(() => store.set(cloudAccountAtom, { plan: 'pro', credits: { remaining: 12, total: 500 } }));
      expect(container.querySelector('.cloud-account')).toHaveTextContent(/^\s*Ada$/);

      act(() => store.set(cloudConfigAtom, { ...config, user: null } as unknown as CloudConfig));
      expect(container.querySelector('.cloud-account')).toBeNull();
    } finally {
      installMcpRuntime(undefined);
    }
  });

  it('keeps the dry run, the resume checkpoint and the queue mode under More', async () => {
    await renderTopBar({ queueMode: 'manual', dryRunPreview: false, resumeCheckpoint: 'run-42 / align_reads' });

    fireEvent.click(screen.getByRole('button', { name: 'Run options' }));
    // The top level: what to run, and how many times.
    const top = screen.getByRole('menu', { name: 'Run options' });
    expect(within(top).getByRole('menuitem', { name: /Run selected nodes/ })).toBeInTheDocument();
    expect(within(top).getByText('Batch count')).toBeInTheDocument();
    expect(within(top).queryByRole('menuitemcheckbox', { name: /Dry run preview/ })).not.toBeInTheDocument();

    fireEvent.click(within(top).getByRole('menuitem', { name: /More/ }));
    const more = screen.getByRole('menu', { name: 'More' });
    const dryRunItem = within(more).getByRole('menuitemcheckbox', { name: /Dry run preview/ });
    expect(dryRunItem).toHaveAttribute('aria-checked', 'false');
    fireEvent.click(dryRunItem);
    expect(store.get(dryRunPreviewAtom)).toBe(true);

    expect(within(more).getByText('Resume checkpoint')).toBeInTheDocument();
    expect(within(more).getByText('run-42 / align_reads')).toBeInTheDocument();
    fireEvent.click(within(more).getByRole('menuitemradio', { name: /Instant/ }));
    expect(store.get(queueModeAtom)).toBe('instant');
    expect(localStorage.getItem('bionodulo.queueMode')).toBe('instant');

    // Choosing a checkpoint opens the runtime artifacts panel, where they are listed.
    openMore();
    fireEvent.click(screen.getByRole('menuitem', { name: /Choose checkpoint/ }));
    expect(store.get(openPanelsAtom)).toEqual(['runtimeArtifacts']);

    openMore();
    fireEvent.click(screen.getByRole('menuitem', { name: /Clear resume checkpoint/ }));
    expect(store.get(resumeCheckpointAtom)).toBeNull();
  });

  it('offers the hosted editor only the batch sheet under More', async () => {
    store.set(cloudConfigAtom, { editorMode: true } as CloudConfig);
    commands.setContext({ editorMode: true });
    await renderTopBar({ queueMode: 'instant', dryRunPreview: true });

    // A local queue mode or dry run means nothing there, so no chip claims one.
    expect(document.querySelector('.run-mode-chip')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Run options' }));
    expect(screen.queryByRole('menuitem', { name: /Run selected nodes/ })).not.toBeInTheDocument();
    const more = openMoreFromOpenMenu();
    expect(within(more).getAllByRole('menuitem').map(item => item.textContent)).toEqual(['Batch from sheet...']);
    expect(within(more).queryByRole('menuitemcheckbox')).not.toBeInTheDocument();
    expect(within(more).queryByRole('menuitemradio')).not.toBeInTheDocument();
  });

  it('names a mode that changes what Run does on the button, and opens the menu from it', async () => {
    await renderTopBar({ queueMode: 'manual' });
    expect(document.querySelector('.run-mode-chip')).toBeNull();

    act(() => show({ queueMode: 'change', dryRunPreview: true }));
    const chip = screen.getByTitle('Dry run · On change is on. Click to change it.');
    expect(chip).toHaveTextContent('Dry run · On change');
    fireEvent.mouseDown(chip);
    fireEvent.click(chip);
    expect(screen.getByRole('menu', { name: 'Run options' })).toBeInTheDocument();
    // A second press on the chip closes the menu instead of opening it again.
    fireEvent.mouseDown(chip);
    fireEvent.click(chip);
    expect(screen.queryByRole('menu', { name: 'Run options' })).not.toBeInTheDocument();

    act(() => show({ queueMode: 'instant' }));
    expect(screen.getByTitle('Instant is on. Click to change it.')).toHaveTextContent('Instant');
  });

  it('names a chosen checkpoint on the button, for the workflow it was chosen for only', async () => {
    const { container } = await renderTopBar({ resumeCheckpoint: 'run-42 / align_reads' });
    const chip = () => container.querySelector('.run-mode-chip-label')?.textContent ?? null;
    expect(chip()).toBe('Resume from checkpoint');
    act(() => store.set(dryRunPreviewAtom, true));
    expect(chip()).toBe('Resume from checkpoint · Dry run');
    act(() => store.set(dryRunPreviewAtom, false));
    act(() => store.set(openWorkflowAtom, { ...OPEN, id: 'another' }));
    expect(chip()).toBeNull();
    act(() => store.set(openWorkflowAtom, OPEN));
    act(() => store.set(resumeCheckpointAtom, null));
    expect(chip()).toBeNull();
  });

  it('names no queue mode for a guest of someone else\'s host, which runs nothing of theirs by itself', async () => {
    await renderTopBar({ queueMode: 'instant' });
    expect(document.querySelector('.run-mode-chip')).toHaveTextContent('Instant');
    act(() => commands.setContext({ hostGuest: true }));
    expect(document.querySelector('.run-mode-chip')).toBeNull();
  });

  it('says on the button and in the menu that a queue mode is paused for the open tab, and why', async () => {
    await renderTopBar({ queueMode: 'change', pause: 'foreign' });
    const foreign = 'Paused: this workflow holds content that was not made here (from a file, a link, an earlier run, a shared session or the assistant). Press Run once to run it; after that your own changes run it again.';
    expect(document.querySelector('.run-mode-chip')).toHaveTextContent('On change, paused');
    expect(document.querySelector('.run-mode-chip')).toHaveAttribute('title', foreign);
    expect(within(openMore()).getByRole('note')).toHaveTextContent(foreign);
    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });

    act(() => show({ queueMode: 'instant', pause: 'room' }));
    expect(document.querySelector('.run-mode-chip')).toHaveTextContent('Instant, paused');
    expect(document.querySelector('.run-mode-chip')).toHaveAttribute(
      'title', 'Paused while this workflow is shared: what others change is not run by itself. Press Run to run it.',
    );
    // Manual runs nothing by itself: nothing to say.
    act(() => show({ queueMode: 'manual', pause: 'room' }));
    expect(document.querySelector('.run-mode-chip')).toBeNull();
  });

  it('says that a queue mode is paused in Spanish too', async () => {
    await renderTopBar({ queueMode: 'change', pause: 'room' }, 'es');
    expect(document.querySelector('.run-mode-chip')).toHaveTextContent('Al cambiar, en pausa');
    expect(document.querySelector('.run-mode-chip')?.getAttribute('title')).toMatch(/^En pausa mientras este flujo de trabajo está compartido/);
  });

  it('opens run options with ArrowDown and focuses the first enabled menu control', async () => {
    await renderTopBar({ queueMode: 'manual' });

    const toggle = screen.getByRole('button', { name: 'Run options' });
    toggle.focus();
    fireEvent.keyDown(toggle, { key: 'ArrowDown' });

    // Nothing is selected: Run selected nodes has nothing to run, so focus starts on the next row.
    expect(screen.getByRole('menu')).toBeInTheDocument();
    expect(screen.getByRole('menuitem', { name: /Run selected nodes/ })).toBeDisabled();
    expect(screen.getByRole('menuitem', { name: /Run on cloud/ })).toHaveFocus();
  });

  it('moves focus through open run options with arrow and home/end keys', async () => {
    act(() => commands.setContext({ hasSelection: true }));
    await renderTopBar({ queueMode: 'manual' });

    const toggle = screen.getByRole('button', { name: 'Run options' });
    toggle.focus();
    fireEvent.keyDown(toggle, { key: 'ArrowDown' });

    const firstControl = screen.getByRole('menuitem', { name: /Run selected nodes/ });
    const increase = screen.getByRole('button', { name: 'Increase batch count' });
    const lastControl = screen.getByRole('menuitem', { name: /History/ });

    const cloud = screen.getByRole('menuitem', { name: /Run on cloud/ });

    expect(firstControl).toHaveFocus();
    fireEvent.keyDown(firstControl, { key: 'ArrowDown' });
    expect(cloud).toHaveFocus();
    fireEvent.keyDown(cloud, { key: 'ArrowDown' });
    expect(increase).toHaveFocus();
    fireEvent.keyDown(increase, { key: 'ArrowUp' });
    expect(cloud).toHaveFocus();
    fireEvent.keyDown(cloud, { key: 'ArrowUp' });
    expect(firstControl).toHaveFocus();
    fireEvent.keyDown(firstControl, { key: 'End' });
    expect(lastControl).toHaveFocus();
    fireEvent.keyDown(lastControl, { key: 'Home' });
    expect(firstControl).toHaveFocus();
  });

  it('closes run options with Escape and restores focus to the toggle', async () => {
    await renderTopBar({ queueMode: 'manual' });

    const toggle = screen.getByRole('button', { name: 'Run options' });
    fireEvent.click(toggle);
    screen.getByRole('menuitem', { name: /More/ }).focus();
    fireEvent.keyDown(document, { key: 'Escape' });

    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(toggle).toHaveFocus();
  });

  describe('when run events stop arriving', () => {
    it('says nothing while the socket was never started, while it makes its first connection, or for a short drop', async () => {
      vi.useFakeTimers();
      await act(async () => { await renderTopBar(); });
      act(() => { vi.advanceTimersByTime(5_000); });
      expect(screen.queryByRole('status')).not.toBeInTheDocument();

      // A backend that is slow to accept the first socket: nothing was lost yet.
      act(() => store.set(connectionStatusAtom, 'reconnecting'));
      act(() => { vi.advanceTimersByTime(10_000); });
      expect(screen.queryByRole('status')).not.toBeInTheDocument();
      act(() => store.set(connectionStatusAtom, 'open'));

      act(() => store.set(connectionStatusAtom, 'reconnecting'));
      act(() => { vi.advanceTimersByTime(1_500); });
      act(() => store.set(connectionStatusAtom, 'open'));
      act(() => { vi.advanceTimersByTime(5_000); });
      expect(screen.queryByRole('status')).not.toBeInTheDocument();
    });

    it('says "Live updates paused" when the socket gave up without ever connecting', async () => {
      vi.useFakeTimers();
      await act(async () => { await renderTopBar(); });
      act(() => store.set(connectionStatusAtom, 'reconnecting'));
      act(() => { vi.advanceTimersByTime(30_000); });
      act(() => store.set(connectionStatusAtom, 'closed'));
      act(() => { vi.advanceTimersByTime(2_100); });
      expect(screen.getByRole('status')).toHaveTextContent('Live updates paused');
    });

    it('says "Reconnecting..." after two seconds, and "Live updates paused" once the socket gave up', async () => {
      vi.useFakeTimers();
      await act(async () => { await renderTopBar(); });
      act(() => store.set(connectionStatusAtom, 'open'));
      act(() => { vi.advanceTimersByTime(100); });

      act(() => store.set(connectionStatusAtom, 'reconnecting'));
      act(() => { vi.advanceTimersByTime(1_900); });
      expect(screen.queryByRole('status')).not.toBeInTheDocument();
      act(() => { vi.advanceTimersByTime(200); });
      expect(screen.getByRole('status')).toHaveTextContent('Reconnecting...');

      act(() => store.set(connectionStatusAtom, 'closed'));
      expect(screen.queryByRole('status')).not.toBeInTheDocument();
      act(() => { vi.advanceTimersByTime(2_100); });
      expect(screen.getByRole('status')).toHaveTextContent('Live updates paused');
      expect(screen.getByRole('status')).toHaveAttribute('title', 'Run progress is not being received. Reload the page to reconnect.');

      act(() => store.set(connectionStatusAtom, 'open'));
      act(() => { vi.advanceTimersByTime(10); });
      expect(screen.queryByRole('status')).not.toBeInTheDocument();
    });
  });
});

/** Opens the More submenu of a run menu that is already open. */
function openMoreFromOpenMenu() {
  fireEvent.click(screen.getByRole('menuitem', { name: /More/ }));
  return screen.getByRole('menu', { name: 'More' });
}
