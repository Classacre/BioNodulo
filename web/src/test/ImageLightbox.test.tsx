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
        isOpen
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

    fireEvent.keyDown(window, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
