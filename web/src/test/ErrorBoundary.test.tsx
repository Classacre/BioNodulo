import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

function ThrowingChild() {
  throw new Error('boom');
}

describe('ErrorBoundary i18n', () => {
  beforeEach(() => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders panel fallback copy from the active locale', async () => {
    const { default: ErrorBoundary } = await import('../components/layout/ErrorBoundary');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <ErrorBoundary name="Inspector">
        <ThrowingChild />
      </ErrorBoundary>,
    );

    expect(screen.getByRole('alert')).toHaveTextContent('El panel Inspector fallo');
    expect(screen.getByText('boom')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Intentar de nuevo' })).toBeInTheDocument();
  });

  it('renders inline fallback copy from the active locale and can retry', async () => {
    const { default: ErrorBoundary } = await import('../components/layout/ErrorBoundary');
    const { setLanguage } = await import('../i18n');
    let shouldThrow = true;

    function RecoverableChild() {
      if (shouldThrow) throw new Error('boom');
      return <div>recuperado</div>;
    }

    await setLanguage('es');

    render(
      <ErrorBoundary name="Consola" variant="inline">
        <RecoverableChild />
      </ErrorBoundary>,
    );

    expect(screen.getByRole('alert')).toHaveTextContent('Consola fallo');
    expect(screen.getByRole('button', { name: 'reintentar' })).toBeInTheDocument();

    shouldThrow = false;
    fireEvent.click(screen.getByRole('button', { name: 'reintentar' }));

    expect(screen.getByText('recuperado')).toBeInTheDocument();
  });

  it('replaces the whole window with a page fallback that can reload and copy details', async () => {
    const { default: ErrorBoundary } = await import('../components/layout/ErrorBoundary');
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    const done = vi.fn();
    (window as unknown as { __bnLoader?: unknown }).__bnLoader = { setProgress: vi.fn(), done, fail: vi.fn() };
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
    const reload = vi.fn();
    vi.stubGlobal('location', { ...window.location, reload });

    render(
      <ErrorBoundary name="app" variant="page">
        <ThrowingChild />
      </ErrorBoundary>,
    );

    expect(screen.getByRole('alert')).toHaveTextContent('BioNodulo ran into an error');
    expect(screen.getByText('boom')).toBeInTheDocument();
    expect(screen.getByText(`Version ${__APP_VERSION__}`)).toBeInTheDocument();
    expect(done).toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Copy details' }));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Details copied' })).toBeInTheDocument());
    expect(writeText.mock.calls[0][0]).toContain(`BioNodulo ${__APP_VERSION__}`);
    expect(writeText.mock.calls[0][0]).toContain('boom');

    fireEvent.click(screen.getByRole('button', { name: 'Reload' }));
    expect(reload).toHaveBeenCalled();
    delete (window as unknown as { __bnLoader?: unknown }).__bnLoader;
    vi.unstubAllGlobals();
  });

  it('shows a dialog crash over the page with Try again and Reload', async () => {
    const { default: ErrorBoundary } = await import('../components/layout/ErrorBoundary');
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');

    const { container } = render(
      <ErrorBoundary name="Dialog" variant="overlay">
        <ThrowingChild />
      </ErrorBoundary>,
    );

    expect(container.querySelector('.modal-overlay')).not.toBeNull();
    expect(screen.getByRole('alert')).toHaveTextContent('Dialog crashed');
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Reload' })).toBeInTheDocument();
  });
});
