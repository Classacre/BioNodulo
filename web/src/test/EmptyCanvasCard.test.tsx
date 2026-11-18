import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import EmptyCanvasCard, { EMPTY_CANVAS_FADE_MS } from '../components/canvas/EmptyCanvasCard';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import { getDefaultStore } from 'jotai';
import { closeQuickAdd, quickAddAtom } from '../features/canvasInput/quickAdd';
import { setLanguage } from '../i18n';
import { setSetting } from '../settings/store';
import { installTestCommands, type TestCommands } from './helpers/commands';

function canvasStub(): WorkflowCanvasRef {
  return { getViewportRect: () => ({ x: 0, y: 0, width: 800, height: 600 }) } as unknown as WorkflowCanvasRef;
}

describe('the empty-canvas card', () => {
  let commands: TestCommands;

  beforeEach(async () => {
    await setLanguage('en');
    commands = installTestCommands({ canvas: canvasStub() });
  });

  afterEach(() => {
    commands.dispose();
    act(() => closeQuickAdd());
    setSetting('bionodulo.canvas.panOnScroll', true);
    vi.useRealTimers();
  });

  it('offers three ways to start, each with its shortcut where it has one', () => {
    render(<EmptyCanvasCard empty />);
    const card = screen.getByRole('region', { name: 'Getting started' });
    expect(card).toHaveClass('empty-canvas-card');
    expect(within(card).getByRole('heading', { name: 'Start a workflow' })).toBeInTheDocument();
    const rows = within(card).getAllByRole('button');
    expect(rows.map(row => row.querySelector('.empty-canvas-row-label')?.textContent)).toEqual([
      'Start from a template', 'Add a node', 'Open a workflow file',
    ]);
    expect(rows[0]).toHaveTextContent('Ctrl+3');
    expect(rows[1]).toHaveTextContent('or double-click anywhere');
    expect(rows[2]).toHaveTextContent('Ctrl+I');
    expect(card).toHaveTextContent('Scroll to pan · Ctrl+scroll to zoom · Space+drag to pan · Right-click for more');
  });

  it('runs the command behind each row', () => {
    render(<EmptyCanvasCard empty />);
    const card = screen.getByRole('region', { name: 'Getting started' });

    fireEvent.click(within(card).getByRole('button', { name: /Start from a template/ }));
    expect(commands.services.togglePanel).toHaveBeenCalledExactlyOnceWith('templates');

    fireEvent.click(within(card).getByRole('button', { name: /Open a workflow file/ }));
    expect(commands.services.openDialog).toHaveBeenCalledExactlyOnceWith('import');

    fireEvent.click(within(card).getByRole('button', { name: /Add a node/ }));
    // Quick Add opens in the middle of the visible canvas.
    expect(getDefaultStore().get(quickAddAtom)).toMatchObject({ flow: { x: 400, y: 300 } });
  });

  it('gives the hints for scrolling that zooms', () => {
    setSetting('bionodulo.canvas.panOnScroll', false);
    render(<EmptyCanvasCard empty />);
    expect(screen.getByRole('region', { name: 'Getting started' }))
      .toHaveTextContent('Scroll to zoom · Space+drag to pan · Right-click for more');
  });

  it('steps aside while Quick Add is open and comes back when it closes without a node', () => {
    vi.useFakeTimers();
    render(<EmptyCanvasCard empty />);
    fireEvent.click(screen.getByRole('button', { name: /Add a node/ }));
    expect(screen.queryByRole('region', { name: 'Getting started' })).not.toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(EMPTY_CANVAS_FADE_MS); });
    expect(document.querySelector('.empty-canvas-layer')).toBeNull();
    act(() => closeQuickAdd());
    expect(screen.getByRole('region', { name: 'Getting started' })).toBeInTheDocument();
  });

  it('is not there while the canvas has a node', () => {
    render(<EmptyCanvasCard empty={false} />);
    expect(screen.queryByRole('region', { name: 'Getting started' })).not.toBeInTheDocument();
    expect(document.querySelector('.empty-canvas-layer')).toBeNull();
  });

  it('fades out when the first node appears and comes back when the last one goes', () => {
    vi.useFakeTimers();
    const { rerender } = render(<EmptyCanvasCard empty />);

    rerender(<EmptyCanvasCard empty={false} />);
    // Still drawn while it fades, but out of reach of the pointer and of assistive technology.
    expect(document.querySelector('.empty-canvas-layer')).toHaveClass('is-leaving');
    expect(screen.queryByRole('region', { name: 'Getting started' })).not.toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(EMPTY_CANVAS_FADE_MS); });
    expect(document.querySelector('.empty-canvas-layer')).toBeNull();

    rerender(<EmptyCanvasCard empty />);
    expect(screen.getByRole('region', { name: 'Getting started' })).toBeInTheDocument();
    expect(document.querySelector('.empty-canvas-layer')).not.toHaveClass('is-leaving');
  });

  it('keeps a card that is shown again before its fade ends', () => {
    vi.useFakeTimers();
    const { rerender } = render(<EmptyCanvasCard empty />);
    rerender(<EmptyCanvasCard empty={false} />);
    act(() => { vi.advanceTimersByTime(EMPTY_CANVAS_FADE_MS / 2); });
    rerender(<EmptyCanvasCard empty />);
    act(() => { vi.advanceTimersByTime(EMPTY_CANVAS_FADE_MS); });
    expect(screen.getByRole('region', { name: 'Getting started' })).toBeInTheDocument();
  });

  it('offers every way to start in the cloud editor too', () => {
    act(() => commands.setContext({ editorMode: true }));
    render(<EmptyCanvasCard empty />);
    expect(within(screen.getByRole('region', { name: 'Getting started' })).getAllByRole('button')).toHaveLength(3);
  });
});
