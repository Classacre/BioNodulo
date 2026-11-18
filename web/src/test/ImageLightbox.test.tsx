import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { LightboxImage } from '../components/modals/ImageLightbox';

const images: LightboxImage[] = [
  { src: '/runs/r1/plot-a.png', alt: 'Plot A', filename: 'plot-a.png' },
  { src: '/runs/r1/plot-b.png', alt: 'Plot B', filename: 'plot-b.png' },
];

describe('ImageLightbox i18n', () => {
  it('renders image controls from the active locale and navigates images', async () => {
    const { default: ImageLightbox } = await import('../components/modals/ImageLightbox');
    const { setLanguage } = await import('../i18n');
    const onClose = vi.fn();

    await setLanguage('es');

    render(
      <ImageLightbox
        images={images}
        initialIndex={0}
        onClose={onClose}
      />,
    );

    expect(screen.getByRole('button', { name: 'Cerrar (Esc)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Anterior (←)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Siguiente (→)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Guardar' })).toHaveAttribute('title', 'Guardar imagen');
    expect(screen.getByText('1 / 2')).toBeInTheDocument();
    expect(screen.getByText('plot-a.png')).toBeInTheDocument();
    expect(screen.getByAltText('Plot A')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Siguiente (→)' }));

    expect(screen.getByText('2 / 2')).toBeInTheDocument();
    expect(screen.getByText('plot-b.png')).toBeInTheDocument();
    expect(screen.getByAltText('Plot B')).toBeInTheDocument();

    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('pages with the arrow keys also after a click on the image, which leaves focus on the overlay', async () => {
    const { default: ImageLightbox } = await import('../components/modals/ImageLightbox');
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    render(<ImageLightbox images={images} initialIndex={0} onClose={vi.fn()} />);

    const overlay = screen.getByRole('dialog', { name: 'plot-a.png' });
    // A click on content that cannot take focus focuses the nearest focusable
    // ancestor: the overlay itself.
    expect(overlay).toHaveAttribute('tabindex', '-1');
    overlay.focus();
    fireEvent.keyDown(overlay, { key: 'ArrowRight' });
    expect(screen.getByText('2 / 2')).toBeInTheDocument();
    fireEvent.keyDown(document.activeElement!, { key: 'ArrowLeft' });
    expect(screen.getByText('1 / 2')).toBeInTheDocument();
  });
});
