import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import MissingToolsDialog from '../features/issues/MissingToolsDialog';
import { setLanguage } from '../i18n';

function show(props: Partial<Parameters<typeof MissingToolsDialog>[0]> = {}) {
  const onChoice = vi.fn();
  const onClose = vi.fn();
  render(<MissingToolsDialog tools={['fastp', 'multiqc', 'samtools']} installable onChoice={onChoice} onClose={onClose} {...props} />);
  return { onChoice, onClose };
}

describe('the missing tools question', () => {
  beforeEach(async () => { await setLanguage('en'); });

  it('names the tools and offers Install and run, Run anyway and Cancel, Install first', () => {
    show();
    const dialog = screen.getByRole('alertdialog', { name: 'This workflow needs 3 tools that are not installed' });
    expect([...dialog.querySelectorAll('code')].map(code => code.textContent)).toEqual(['fastp', 'multiqc', 'samtools']);
    expect(screen.getByRole('button', { name: 'Install and run' })).toHaveFocus();
    expect(screen.getAllByRole('button').map(button => button.textContent)).toEqual(['Cancel', 'Run anyway', 'Install and run']);
  });

  it.each([
    ['Install and run', 'install'],
    ['Run anyway', 'runAnyway'],
    ['Cancel', 'cancel'],
  ])('answers %s once and closes', (label, choice) => {
    const { onChoice, onClose } = show();
    fireEvent.click(screen.getByRole('button', { name: label }));
    fireEvent.click(screen.getByRole('button', { name: label }));
    expect(onChoice).toHaveBeenCalledExactlyOnceWith(choice);
    expect(onClose).toHaveBeenCalledOnce();
  });

  it('takes Escape as Cancel', () => {
    const { onChoice } = show();
    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
    expect(onChoice).toHaveBeenCalledExactlyOnceWith('cancel');
  });

  it('offers no install when nothing can be installed from here, and speaks of the environment when no tool is named', () => {
    show({ tools: [], installable: false });
    expect(screen.getByRole('alertdialog', { name: "This workflow's environment is not installed" })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Install and run' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Run anyway' })).toHaveFocus();
    expect(screen.getByText(/cannot be installed from here/)).toBeInTheDocument();
  });

  it('speaks of one tool as one, and of several or of the environment as several', () => {
    show({ tools: ['fastp'] });
    expect(screen.getByText('Install it now and the run starts when it is ready, or run anyway: the steps that need it will fail.')).toBeInTheDocument();
    show({ tools: ['fastp'], installable: false });
    expect(screen.getByText('It cannot be installed from here; Issues says more about it. Run anyway and the steps that need it will fail.')).toBeInTheDocument();
    show({ tools: [], installable: true });
    expect(screen.getByText(/^Install them now/)).toBeInTheDocument();
  });

  it('says an environment that is there is not ready, rather than not installed', () => {
    show({ tools: [], installable: true, environmentPresent: true });
    expect(screen.getByRole('alertdialog', { name: "This workflow's environment is not ready to run in" })).toBeInTheDocument();
  });

  it('reads in Spanish', async () => {
    await setLanguage('es');
    show({ tools: ['fastp'] });
    expect(screen.getByRole('alertdialog', { name: 'Este flujo de trabajo necesita 1 herramienta que no está instalada' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Instalar y ejecutar' })).toBeInTheDocument();
  });
});
