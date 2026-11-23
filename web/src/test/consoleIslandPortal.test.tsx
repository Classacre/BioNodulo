import { act, fireEvent, render, screen } from '@testing-library/react';
import { Provider } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import DynamicIsland from '../components/layout/status-island/DynamicIsland';
import { EMPTY_DOI_TELEMETRY, type DoiTelemetry } from '../components/layout/status-island/DoiTelemetryPanel';
import BottomConsole from '../components/layout/BottomConsole';
import { dismissAllNotifications, notify } from '../state/notifications';
import type { Workflow } from '../types';
import '../i18n';

vi.mock('../api/client', () => ({ apiGet: vi.fn(), apiGetText: vi.fn() }));

const workflow: Workflow = { id: 'synthetic', name: 'Island audit', app: 'bionodulo', version: '2.0',
  nodes: [{ id: 'source', type: 'string_format', position: [0, 0], params: { template: 'A' } }],
  edges: [], groups: [], outputs: {} };

// The shell: the canvas holds the island; the console, while open, is the
// shell's next row.
function Harness({ open, doi = EMPTY_DOI_TELEMETRY, consoleKey = 0, hidden = false }: {
  open: boolean; doi?: DoiTelemetry; consoleKey?: number; hidden?: boolean;
}) {
  return <Provider><div className="app-shell"><div className="main-canvas">
    <DynamicIsland workflow={workflow} systemStats={false} doi={doi} hidden={hidden} />
  </div>
  {open && <BottomConsole key={consoleKey} editorMode onClose={() => undefined} />}
  </div></Provider>;
}

beforeEach(() => {
  dismissAllNotifications();
});
afterEach(() => {
  act(() => dismissAllNotifications());
  vi.useRealTimers(); vi.restoreAllMocks();
});

describe('the status island stays in the canvas when the console opens', () => {
  it('keeps its place, its pinned full mode, the AI build and actionable notifications across the console opening, being replaced and closing', () => {
    const doi = { ...EMPTY_DOI_TELEMETRY, active: true, result: 'running' as const,
      lines: ['Verified stage'], thinking: 'Retained reasoning', outputTokens: 17 };
    const action = vi.fn();
    const view = render(<Harness open={false} doi={doi} />);
    const canvas = view.container.querySelector('.main-canvas')!;
    fireEvent.click(view.container.querySelector('.island-pill')!);
    act(() => { notify({ id: 'persistent', title: 'Review required', tone: 'error', duration: 0,
      actions: [{ label: 'Review output', onClick: action }] }); });
    const island = view.container.querySelector('.island-full')!;
    expect(island.parentElement).toBe(canvas);

    view.rerender(<Harness open doi={doi} />);
    // The same element, under the same parent: nothing was moved into the console.
    expect(view.container.querySelector('.island-full')).toBe(island);
    expect(island.parentElement).toBe(canvas);
    const consoleElement = view.container.querySelector('.bottom-console')!;
    expect(consoleElement.querySelector('.island')).toBeNull();
    expect(consoleElement.querySelector('.console-status-slot')).toBeNull();
    expect(consoleElement.querySelector('.console-tabs')?.nextElementSibling).toHaveClass('console-body');
    expect(island.textContent).toContain('Retained reasoning');
    fireEvent.click(screen.getByRole('button', { name: 'Review output' })); expect(action).toHaveBeenCalledWith('persistent');
    act(() => { notify({ id: 'new-inline', title: 'New error while Console is open', tone: 'error', duration: 0 }); });
    expect(island.textContent).toContain('New error while Console is open');

    view.rerender(<Harness open doi={doi} consoleKey={1} />);
    expect(view.container.querySelector('.bottom-console')).not.toBe(consoleElement);
    expect(view.container.querySelector('.island-full')).toBe(island);
    expect(island.parentElement).toBe(canvas);
    expect(screen.getByRole('button', { name: 'Close console' })).toBeInTheDocument();

    view.rerender(<Harness open={false} doi={doi} />);
    expect(view.container.querySelector('.bottom-console')).toBeNull();
    expect(view.container.querySelector('.island-full')).toBe(island);
    expect(island.parentElement).toBe(canvas);
    expect(screen.getByText('New error while Console is open')).toBeInTheDocument();
  });

  it('keeps the original toast expiry and peek state when the console opens and closes', () => {
    vi.useFakeTimers();
    const view = render(<Harness open={false} />);
    const canvas = view.container.querySelector('.main-canvas')!;
    act(() => { notify({ id: 'timed', title: 'Visible timed notification', duration: 5000 }); });
    expect(canvas.querySelector(':scope > .island-peek')).not.toBeNull();
    act(() => vi.advanceTimersByTime(2000));
    view.rerender(<Harness open />);
    expect(canvas.querySelector(':scope > .island-peek')).not.toBeNull();
    expect(screen.getByText(/Visible timed notification/)).toBeInTheDocument();
    act(() => vi.advanceTimersByTime(2999));
    expect(screen.getByText(/Visible timed notification/)).toBeInTheDocument();
    act(() => vi.advanceTimersByTime(1));
    expect(screen.queryByText(/Visible timed notification/)).toBeNull();
    expect(canvas.querySelector(':scope > .island-min')).not.toBeNull();
    view.rerender(<Harness open={false} />);
    expect(canvas.querySelector(':scope > .island-min')).not.toBeNull();
  });

  it('is hidden in focus mode and comes back in the mode it was pinned to', () => {
    const view = render(<Harness open />);
    fireEvent.click(view.container.querySelector('.island-pill')!);
    view.rerender(<Harness open hidden />);
    expect(view.container.querySelector('.island')).toBeNull();
    view.rerender(<Harness open />);
    expect(view.container.querySelector('.main-canvas > .island-full')).not.toBeNull();
  });
});
