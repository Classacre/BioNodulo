import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

describe('WorkflowTabs i18n', () => {
  beforeEach(() => {
    vi.stubGlobal('ResizeObserver', class ResizeObserver {
      observe() {}
      unobserve() {}
      disconnect() {}
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('renders fallback names, actions, and context menu labels from the active locale', async () => {
    const { default: WorkflowTabs } = await import('../components/layout/WorkflowTabs');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <WorkflowTabs
        tabs={[
          { id: 'wf-untitled', name: 'Untitled', dirty: true },
          { id: 'wf-rna', name: 'RNA workflow', dirty: false },
        ]}
        active={0}
        onChange={() => undefined}
        onClose={() => undefined}
        onCloseMany={() => undefined}
        onAdd={() => undefined}
        onRename={() => undefined}
        onDuplicate={() => undefined}
      />,
    );

    expect(screen.getByText('Sin título')).toBeInTheDocument();
    expect(screen.getByTitle('Cambios sin guardar')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Nueva pestaña de flujo de trabajo' })).toHaveAttribute('title', 'Nuevo flujo de trabajo');
    expect(screen.queryByRole('button', { name: 'Nueva pestana de workflow' })).not.toBeInTheDocument();
    expect(screen.queryByTitle('Nuevo workflow')).not.toBeInTheDocument();

    fireEvent.contextMenu(screen.getByText('RNA workflow'));

    expect(screen.getByText('Renombrar')).toBeInTheDocument();
    expect(screen.getByText('Duplicar')).toBeInTheDocument();
    expect(screen.getByText('Cerrar pestaña')).toBeInTheDocument();
    expect(screen.getByText('Cerrar pestañas a la izquierda')).toBeInTheDocument();
    expect(screen.getByText('Cerrar pestañas a la derecha')).toBeInTheDocument();
    expect(screen.getByText('Cerrar otras pestañas')).toBeInTheDocument();
  });

  it('keeps the scroll buttons and "+" beside the scrolling strip, so they never cover a tab', async () => {
    const { default: WorkflowTabs } = await import('../components/layout/WorkflowTabs');
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    // jsdom lays nothing out: the strip is told it has more tabs than it shows.
    const scrollWidth = vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockReturnValue(2000);
    const clientWidth = vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(600);
    try {
      const { container } = render(
        <WorkflowTabs
          tabs={Array.from({ length: 12 }, (_, index) => ({ id: `wf-${index}`, name: `Workflow ${index}`, dirty: false }))}
          active={0}
          onChange={() => undefined}
          onClose={() => undefined}
          onCloseMany={() => undefined}
          onAdd={() => undefined}
        />,
      );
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
