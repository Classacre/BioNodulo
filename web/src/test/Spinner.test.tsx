import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

describe('Spinner i18n', () => {
  it('uses the active locale for its default accessible label', async () => {
    const { Spinner } = await import('../components/ui/Spinner');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(<Spinner />);

    expect(screen.getByRole('status', { name: 'Cargando...' })).toBeInTheDocument();
  });

  it('keeps explicit accessible labels unchanged', async () => {
    const { Spinner } = await import('../components/ui/Spinner');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(<Spinner label="Loading alignment index" />);

    expect(screen.getByRole('status', { name: 'Loading alignment index' })).toBeInTheDocument();
  });
});
