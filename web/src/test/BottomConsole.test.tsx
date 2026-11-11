import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { Provider, createStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RunRecord } from '../types';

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

describe('BottomConsole i18n', () => {
  beforeEach(() => {
    apiMocks.apiGetText.mockReset();
    loggingMock.logError.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('persists the final drag height across mouse-up and remount in both directions', async () => {
    const { setLanguage } = await import('../i18n'); await setLanguage('en');
    const { default: BottomConsole } = await import('../components/layout/BottomConsole');
    localStorage.setItem('bionodulo.console.height', '280');
    const mount = () => render(<Provider><BottomConsole queue={[]} history={[]} editorMode onClose={() => undefined} /></Provider>);
    let view = mount();
    expect(screen.getByRole('region', { name: 'Console' })).toHaveStyle({ height: '280px' });
    fireEvent.mouseDown(screen.getByTitle('Drag to resize'), { clientY: 400 });
    fireEvent.mouseMove(window, { clientY: 320 });
    expect(screen.getByRole('region', { name: 'Console' })).toHaveStyle({ height: '360px' });
    fireEvent.mouseUp(window); view.unmount(); view = mount();
    expect(screen.getByRole('region', { name: 'Console' })).toHaveStyle({ height: '360px' });
    fireEvent.mouseDown(screen.getByTitle('Drag to resize'), { clientY: 400 });
    fireEvent.mouseMove(window, { clientY: 480 });
    expect(screen.getByRole('region', { name: 'Console' })).toHaveStyle({ height: '280px' });
    fireEvent.mouseUp(window); view.unmount(); view = mount();
    expect(screen.getByRole('region', { name: 'Console' })).toHaveStyle({ height: '280px' });
    view.unmount();
  });

  it('reports actual resized, canvas-capped and focus-hidden console height without losing the requested height', async () => {
    const { setLanguage } = await import('../i18n'); await setLanguage('en');
    const { default: BottomConsole } = await import('../components/layout/BottomConsole');
    localStorage.setItem('bionodulo.console.height', '430');
    let canvasHeight = 644; let visible = true;
    let notify: () => void = () => undefined;
    const disconnect = vi.fn();
    vi.stubGlobal('ResizeObserver', class {
      constructor(callback: () => void) { notify = callback; }
      observe() {} disconnect = disconnect;
    });
    const rect = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      return { x: 0, y: 0, top: 0, left: 0, right: 240, bottom: 0, width: 240,
        height: visible ? Math.min(parseFloat(this.style.height) || 0, canvasHeight) : 0,
        toJSON: () => ({}) };
    });
    const onHeightChange = vi.fn(); const onClose = vi.fn();
    const view = render(<Provider><BottomConsole queue={[]} history={[]} onClose={onClose} onHeightChange={onHeightChange} /></Provider>);
    const consoleElement = screen.getByRole('region', { name: 'Console' });
    expect(consoleElement).toHaveStyle({ height: '430px' });
    expect(onHeightChange).toHaveBeenLastCalledWith(430);
    fireEvent.mouseDown(screen.getByTitle('Drag to resize'), { clientY: 400 });
    fireEvent.mouseMove(window, { clientY: 320 }); fireEvent.mouseUp(window);
    notify();
    expect(consoleElement).toHaveStyle({ height: '510px' });
    expect(onHeightChange).toHaveBeenLastCalledWith(510);
    canvasHeight = 360; notify();
    expect(onHeightChange).toHaveBeenLastCalledWith(360);
    expect(consoleElement).toHaveStyle({ height: '510px' });
    visible = false; notify(); expect(onHeightChange).toHaveBeenLastCalledWith(0);
    visible = true; notify(); expect(onHeightChange).toHaveBeenLastCalledWith(360);
    fireEvent.click(screen.getByRole('button', { name: 'Close console' })); expect(onClose).toHaveBeenCalledOnce();
    view.unmount(); expect(disconnect).toHaveBeenCalledOnce();
    expect(onHeightChange).toHaveBeenLastCalledWith(0);
    rect.mockRestore();
  });

  it('renders console tabs and empty states from the active locale', async () => {
    const { default: BottomConsole } = await import('../components/layout/BottomConsole');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <Provider>
        <BottomConsole
          queue={[]}
          history={[]}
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
      <Provider>
        <BottomConsole
          queue={[]}
          history={[historyRun]}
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
      <Provider>
        <BottomConsole
          queue={[]}
          history={[historyRun, htmlRun]}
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
    const { logsAtom } = await import('../state/runAtoms');
    const store = createStore();

    await setLanguage('es');
    store.set(logsAtom, [{
      level: 'info',
      message: 'Runtime emitted a log without identifiers',
      timestamp: '2026-06-07T05:00:00.000Z',
    }]);

    render(
      <Provider store={store}>
        <BottomConsole
          queue={[]}
          history={[]}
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
