import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

describe('HtmlPreviewModal i18n', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('renders preview toolbar actions from the active locale', async () => {
    const { default: HtmlPreviewModal } = await import('../components/modals/HtmlPreviewModal');
    const { setLanguage } = await import('../i18n');
    const onClose = vi.fn();
    const open = vi.fn();

    vi.stubGlobal('open', open);
    await setLanguage('es');

    render(
      <HtmlPreviewModal
        src="/reports/multiqc.html"
        filename="multiqc.html"
        isOpen
        onClose={onClose}
      />,
    );

    expect(screen.getByText('multiqc.html')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Guardar' })).toHaveAttribute('title', 'Descargar HTML');
    expect(screen.getByRole('button', { name: 'Abrir' })).toHaveAttribute('title', 'Abrir en una pestaña nueva');
    expect(screen.getByRole('button', { name: 'Cerrar (Esc)' })).toBeInTheDocument();
    expect(screen.getByTitle('multiqc.html')).toHaveAttribute('sandbox', 'allow-scripts');

    fireEvent.click(screen.getByRole('button', { name: 'Abrir' }));
    expect(open).toHaveBeenCalledWith('/reports/multiqc.html', '_blank', 'noopener,noreferrer');

    fireEvent.keyDown(window, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
