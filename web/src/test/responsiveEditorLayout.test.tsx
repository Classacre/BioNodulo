import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ModalHost, type ModalShell } from '../features/modals/ModalHost';
import { closeModal, openModal, useModalOpen } from '../features/modals/modalRegistry';
import { useResponsiveEditorLayout } from '../hooks/useResponsiveEditorLayout';
import type { Workflow } from '../types';
import '../i18n';

// The AI drawer's code arrives on first open (React.lazy). This stand-in
// renders a drawer of a set width and reports it the way the real one does.
const drawer = vi.hoisted(() => ({ width: 520 }));
vi.mock('../components/modals/AIWorkflowModal', async () => {
  const { createElement } = await import('react');
  return {
    default: ({ drawerRef }: { drawerRef?: (element: HTMLElement | null) => void }) =>
      createElement('div', { className: 'ai-drawer', ref: drawerRef, style: { width: `${drawer.width}px` } }),
  };
});

const workflow: Workflow = { id: 'wf', version: '1', app: 'bionodulo', name: 'Flow', description: '', nodes: [], edges: [], groups: [] };

function Editor() {
  const ai = useModalOpen('ai');
  const layout = useResponsiveEditorLayout({ ai, runs: false, comments: false }, { ai: vi.fn(), runs: vi.fn(), comments: vi.fn() });
  const shell: ModalShell = {
    workflow, objectInfo: {}, consoleExclusive: false, aiDrawerRef: layout.aiDrawerRef,
    updateWorkflow: vi.fn(), importWorkflow: vi.fn(), applyWorkflow: vi.fn(), submitBatch: vi.fn(),
    focusNode: vi.fn(), openRecent: vi.fn(), openCloudWorkflow: vi.fn(), newCloudWorkflow: vi.fn(),
  };
  return (
    <>
      <div className="main-canvas" style={{ width: '1200px' }} />
      <output aria-label="AI drawer width">{layout.aiWidth}</output>
      <ModalHost shell={shell} />
    </>
  );
}

// jsdom lays nothing out: an element is as wide as its inline style says, and
// the size observers fire when the test says so.
const observers = new Set<() => void>();
class FakeResizeObserver {
  private readonly callback: () => void;
  constructor(callback: () => void) { this.callback = callback; }
  observe() { observers.add(this.callback); }
  unobserve() {}
  disconnect() { observers.delete(this.callback); }
}

beforeEach(() => {
  drawer.width = 520;
  vi.stubGlobal('ResizeObserver', FakeResizeObserver);
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
    const width = parseFloat(this.style.width) || 0;
    return { x: 0, y: 0, top: 0, left: 0, right: width, bottom: 0, width, height: 0, toJSON: () => ({}) } as DOMRect;
  });
});

afterEach(() => {
  act(() => closeModal('ai'));
  cleanup();
  observers.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('editor layout and the lazily loaded AI drawer', () => {
  it('measures the drawer when it mounts after its code loads, and follows its resizes', async () => {
    render(<Editor />);
    const width = screen.getByRole('status', { name: 'AI drawer width' });

    act(() => openModal('ai'));
    // The drawer's code is still loading: nothing is on screen and nothing is reserved.
    expect(document.querySelector('.ai-drawer')).toBeNull();
    expect(width).toHaveTextContent('0');

    expect(await screen.findByText('520')).toBe(width);
    expect(document.querySelector('.ai-drawer')).not.toBeNull();

    // The user drags the drawer's edge: the observer started on the mounted drawer reports it.
    drawer.width = 600;
    (document.querySelector('.ai-drawer') as HTMLElement).style.width = '600px';
    act(() => { for (const measure of observers) measure(); });
    expect(width).toHaveTextContent('600');

    act(() => closeModal('ai'));
    expect(width).toHaveTextContent('0');
  });
});
