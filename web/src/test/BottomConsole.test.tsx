import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { Provider, createStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { LogEntry, RunRecord } from '../types';

const apiMocks = vi.hoisted(() => ({
  apiGetText: vi.fn(),
}));

const loggingMock = vi.hoisted(() => ({
  logError: vi.fn(),
}));

vi.mock('../api/client', () => apiMocks);
vi.mock('../state/logging', () => loggingMock);

function runRecord(partial: Partial<RunRecord> & Pick<RunRecord, 'run_id' | 'status'>): RunRecord {
  return {
    workflow_name: '',
    node_statuses: [],
    node_outputs: {},
    execution_plan: [],
    previews: {},
    artifacts: {},
    ...partial,
  };
}

function logLine(node_id: string, message: string, patch: Partial<LogEntry> = {}): LogEntry {
  return { run_id: 'run-1', node_id, level: 'info', message, timestamp: '2026-11-12T10:00:00.000Z', ...patch };
}

async function consoleStore(runs: RunRecord[] = [], logs: LogEntry[] = []) {
  const { runsAtom } = await import('../state/runs');
  const { logsAtom } = await import('../state/logs');
  const store = createStore();
  store.set(runsAtom, runs);
  store.set(logsAtom, logs);
  return store;
}

describe('BottomConsole i18n', () => {
  beforeEach(() => {
    apiMocks.apiGetText.mockReset();
    loggingMock.logError.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('persists the final drag height across pointer-up and remount in both directions', async () => {
    const { setLanguage } = await import('../i18n'); await setLanguage('en');
    const { default: BottomConsole } = await import('../components/layout/BottomConsole');
    localStorage.setItem('bionodulo.console.height', '280');
    const mount = () => render(<Provider><BottomConsole editorMode onClose={() => undefined} /></Provider>);
    const region = () => screen.getByRole('region', { name: 'Console' });
    const handle = () => screen.getByRole('separator', { name: 'Resize Console panel' });
    let view = mount();
    expect(region()).toHaveStyle({ height: '280px' });
    fireEvent.pointerDown(handle(), { clientY: 400, pointerId: 1, button: 0 });
    fireEvent.pointerMove(handle(), { clientY: 320, pointerId: 1 });
    expect(region()).toHaveStyle({ height: '360px' });
    fireEvent.pointerUp(handle(), { pointerId: 1 }); view.unmount(); view = mount();
    expect(region()).toHaveStyle({ height: '360px' });
    expect(handle()).toHaveAttribute('aria-valuenow', '360');
    fireEvent.pointerDown(handle(), { clientY: 400, pointerId: 2, button: 0 });
    fireEvent.pointerMove(handle(), { clientY: 480, pointerId: 2 });
    expect(region()).toHaveStyle({ height: '280px' });
    fireEvent.pointerCancel(handle(), { pointerId: 2 }); view.unmount(); view = mount();
    expect(region()).toHaveStyle({ height: '280px' });
    view.unmount();
  });

  it('resizes from the keyboard within the allowed range', async () => {
    const { setLanguage } = await import('../i18n'); await setLanguage('en');
    const { default: BottomConsole } = await import('../components/layout/BottomConsole');
    localStorage.setItem('bionodulo.console.height', '300');
    render(<Provider><BottomConsole onClose={() => undefined} /></Provider>);
    const region = screen.getByRole('region', { name: 'Console' });
    const handle = screen.getByRole('separator', { name: 'Resize Console panel' });
    expect(handle).toHaveAttribute('tabindex', '0');
    expect(handle).toHaveAttribute('aria-orientation', 'horizontal');
    fireEvent.keyDown(handle, { key: 'ArrowUp' });
    expect(region).toHaveStyle({ height: '316px' });
    fireEvent.keyDown(handle, { key: 'ArrowDown', shiftKey: true });
    expect(region).toHaveStyle({ height: '252px' });
    fireEvent.keyDown(handle, { key: 'End' });
    expect(region).toHaveStyle({ height: '800px' });
    fireEvent.keyDown(handle, { key: 'ArrowUp' });
    expect(region).toHaveStyle({ height: '800px' });
    fireEvent.keyDown(handle, { key: 'Home' });
    expect(region).toHaveStyle({ height: '120px' });
    expect(localStorage.getItem('bionodulo.console.height')).toBe('120');
  });

  it.each([
    ['not-a-number', '280px'],
    ['5000', '800px'],
    ['10', '120px'],
  ])('reads a stored height of %s as %s', async (stored, height) => {
    const { default: BottomConsole } = await import('../components/layout/BottomConsole');
    localStorage.setItem('bionodulo.console.height', stored);
    render(<Provider><BottomConsole onClose={() => undefined} /></Provider>);
    expect(screen.getByRole('region')).toHaveStyle({ height });
  });

  it('writes its measured height to the shell and reports only when the canvas controls stop or start fitting', async () => {
    const { setLanguage } = await import('../i18n'); await setLanguage('en');
    const { default: BottomConsole } = await import('../components/layout/BottomConsole');
    localStorage.setItem('bionodulo.console.height', '430');
    let cap = 644; let visible = true;
    let notify: () => void = () => undefined;
    const disconnect = vi.fn();
    vi.stubGlobal('ResizeObserver', class {
      constructor(callback: () => void) { notify = callback; }
      observe() {} disconnect = disconnect;
    });
    const rect = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      return { x: 0, y: 0, top: 0, left: 0, right: 240, bottom: 0, width: 240,
        height: visible ? Math.min(parseFloat(this.style.height) || 0, cap) : 0,
        toJSON: () => ({}) };
    });
    const onFits = vi.fn(); const onClose = vi.fn();
    const shell = (canvasHeight: number) => (
      <Provider>
        <div className="app-shell" data-testid="shell">
          <BottomConsole canvasHeight={canvasHeight} onClose={onClose} onChromeFitsChange={onFits} />
        </div>
      </Provider>
    );
    const view = render(shell(644));
    const consoleHeight = () => screen.getByTestId('shell').style.getPropertyValue('--console-height');
    const handle = screen.getByRole('separator');
    expect(consoleHeight()).toBe('430px');
    expect(onFits.mock.calls).toEqual([[true]]);

    fireEvent.pointerDown(handle, { clientY: 400, pointerId: 1, button: 0 });
    fireEvent.pointerMove(handle, { clientY: 320, pointerId: 1 }); fireEvent.pointerUp(handle, { pointerId: 1 });
    notify();
    expect(screen.getByRole('region', { name: 'Console' })).toHaveStyle({ height: '510px' });
    expect(consoleHeight()).toBe('510px');
    expect(onFits.mock.calls).toEqual([[true], [false]]);

    // The canvas shrinks: CSS caps the console at the canvas height.
    cap = 360; view.rerender(shell(360)); notify();
    expect(consoleHeight()).toBe('360px');
    expect(onFits).toHaveBeenCalledTimes(2);
    visible = false; notify();
    expect(consoleHeight()).toBe('0px');
    expect(onFits).toHaveBeenLastCalledWith(true);
    visible = true; notify();
    expect(onFits).toHaveBeenLastCalledWith(false);

    fireEvent.click(screen.getByRole('button', { name: 'Close console' })); expect(onClose).toHaveBeenCalledOnce();
    view.unmount(); expect(disconnect).toHaveBeenCalledOnce();
    expect(onFits).toHaveBeenLastCalledWith(true);
    rect.mockRestore();
  });

  it('renders console tabs and empty states from the active locale', async () => {
    const { default: BottomConsole } = await import('../components/layout/BottomConsole');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <Provider>
        <BottomConsole
          onClose={() => undefined}
        />
      </Provider>,
    );

    expect(screen.getByRole('button', { name: 'Registros' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Cola (0)' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Historial (0)' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Previsualizaciones' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Informe' })).toBeInTheDocument();
    expect(screen.getByTitle('Cerrar consola')).toBeInTheDocument();
    expect(screen.getByText('Todavía no hay registros. Ejecuta un flujo de trabajo para verlos.')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Previsualizaciones' }));
    expect(screen.getByText('Todavía no hay previsualizaciones. Ejecuta un flujo de trabajo que genere gráficos o informes HTML.')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Informe' }));
    expect(screen.getByText('Los informes de procedencia estarán disponibles cuando una ejecución termine o falle.')).toBeInTheDocument();
  });

  it('localizes report fetch failures while logging the raw error', async () => {
    const { default: BottomConsole } = await import('../components/layout/BottomConsole');
    const { setLanguage } = await import('../i18n');
    const reportError = new Error('report unavailable');
    apiMocks.apiGetText.mockRejectedValueOnce(reportError);

    await setLanguage('es');

    const historyRun = runRecord({
      run_id: 'history-run-report',
      status: 'completed',
      workflow_name: 'Report workflow',
      end_time: new Date().toISOString(),
    });

    render(
      <Provider store={await consoleStore([historyRun])}>
        <BottomConsole
          onClose={() => undefined}
        />
      </Provider>,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Informe' }));

    await waitFor(() => expect(screen.getByText('No se pudo cargar el informe de procedencia')).toBeInTheDocument());
    expect(screen.queryByText('report unavailable')).not.toBeInTheDocument();
    expect(apiMocks.apiGetText).toHaveBeenCalledWith('/api/runs/history-run-report/report');
    expect(loggingMock.logError).toHaveBeenCalledWith('console.report.fetch', reportError);
  });

  it('renders preview image and HTML labels from the active locale', async () => {
    const { default: BottomConsole } = await import('../components/layout/BottomConsole');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    const historyRun = runRecord({
      run_id: 'history-run-1',
      status: 'completed',
      workflow_name: 'Preview workflow',
      previews: { plot_node: '/runs/history-run-1/plot_node/plot.png' },
    });
    const htmlRun = runRecord({
      run_id: 'history-run-2',
      status: 'completed',
      workflow_name: 'HTML workflow',
      previews: { report_node: '/runs/history-run-2/report_node/report.html' },
    });

    render(
      <Provider store={await consoleStore([historyRun, htmlRun])}>
        <BottomConsole
          onClose={() => undefined}
        />
      </Provider>,
    );

    fireEvent.click(screen.getByRole('button', { name: /Previsualizaciones/ }));

    expect(screen.getByRole('img', { name: 'Previsualización plot_node' })).toBeInTheDocument();
    expect(screen.queryByRole('img', { name: 'Preview plot_node' })).not.toBeInTheDocument();
    expect(screen.getByText('Informe HTML')).toBeInTheDocument();
    expect(screen.queryByText('HTML')).not.toBeInTheDocument();
  });

  it('renders missing log run and node labels from the active locale', async () => {
    const { default: BottomConsole } = await import('../components/layout/BottomConsole');
    const { setLanguage } = await import('../i18n');
    const store = await consoleStore([], [{
      level: 'info',
      message: 'Runtime emitted a log without identifiers',
      timestamp: '2026-06-07T05:00:00.000Z',
    } as LogEntry]);

    await setLanguage('es');

    render(
      <Provider store={store}>
        <BottomConsole
          onClose={() => undefined}
        />
      </Provider>,
    );

    expect(screen.getByText('Desconocido')).toBeInTheDocument();
    expect(screen.queryByText('unknown')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Desconocido/ }));

    expect(screen.getByText('[Desconocido]')).toBeInTheDocument();
    expect(screen.queryByText('[unknown]')).not.toBeInTheDocument();
  });
});

describe('BottomConsole log tree', () => {
  beforeEach(async () => {
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
  });

  it('keeps a node open while it runs, closes it when it completes, and keeps failed and user-opened nodes open', async () => {
    const { default: BottomConsole } = await import('../components/layout/BottomConsole');
    const { runsAtom } = await import('../state/runs');
    const running = runRecord({ run_id: 'run-1', status: 'running', node_statuses: [
      { node_id: 'align', status: 'running' }, { node_id: 'sort', status: 'running' }, { node_id: 'call', status: 'running' },
    ] });
    const store = await consoleStore([running], [
      logLine('align', 'ALIGN LINE'), logLine('sort', 'SORT LINE'), logLine('call', 'CALL LINE'),
    ]);
    render(<Provider store={store}><BottomConsole onClose={() => undefined} /></Provider>);
    fireEvent.click(screen.getByRole('button', { name: /run-1/ }));
    expect(screen.getByText('ALIGN LINE')).toBeInTheDocument();
    expect(screen.getByText('SORT LINE')).toBeInTheDocument();

    // The user collapses a running node, and it stays collapsed.
    fireEvent.click(screen.getByRole('button', { name: /^call/ }));
    expect(screen.queryByText('CALL LINE')).not.toBeInTheDocument();

    act(() => store.set(runsAtom, [{ ...running, node_statuses: [
      { node_id: 'align', status: 'completed' }, { node_id: 'sort', status: 'error', error: 'bad' }, { node_id: 'call', status: 'running' },
    ] }]));
    expect(screen.queryByText('ALIGN LINE')).not.toBeInTheDocument();
    expect(screen.getByText('SORT LINE')).toBeInTheDocument();
    expect(screen.queryByText('CALL LINE')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /^align/ }));
    expect(screen.getByText('ALIGN LINE')).toBeInTheDocument();
  });

  it('shares one line budget across open nodes, newest first, and shows earlier lines on request', async () => {
    const { default: BottomConsole } = await import('../components/layout/BottomConsole');
    const nodes = Array.from({ length: 10 }, (_, i) => `node-${i}`);
    const logs = nodes.flatMap(nodeId => Array.from({ length: 300 }, (_, i) => logLine(nodeId, `${nodeId} line ${i}`)));
    const run = runRecord({ run_id: 'run-1', status: 'running', node_statuses: nodes.map(node_id => ({ node_id, status: 'running' as const })) });
    const { container } = render(<Provider store={await consoleStore([run], logs)}><BottomConsole onClose={() => undefined} /></Provider>);
    fireEvent.click(screen.getByRole('button', { name: /run-1/ }));

    expect(container.querySelectorAll('.console-log-line')).toHaveLength(2000);
    // The newest eight nodes get their 250-line tail; the oldest two wait for a click.
    expect(screen.getByText('node-9 line 299')).toBeInTheDocument();
    expect(screen.queryByText('node-9 line 49')).not.toBeInTheDocument();
    expect(screen.queryByText('node-0 line 299')).not.toBeInTheDocument();

    const earlier = screen.getAllByRole('button', { name: /Show .* earlier line/ });
    expect(earlier).toHaveLength(10);
    fireEvent.click(earlier[0]);
    expect(screen.getByText('node-0 line 0')).toBeInTheDocument();
    expect(screen.getByText('node-0 line 299')).toBeInTheDocument();
  });
});
