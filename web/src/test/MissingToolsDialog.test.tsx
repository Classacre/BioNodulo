import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import linuxOnly from '../../../tests/fixtures/linux_only_steps.json';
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

  it('says on a Mac that a tool may not exist for it, before the installation has found out', () => {
    show({ unproven: true });
    expect(screen.getByText(/^Install them now/)).toBeInTheDocument();
    expect(screen.getByText('Not every tool exists for a Mac. The installation says which ones do not, and the workflow can then run on the cloud.')).toBeInTheDocument();
  });

  it('names what the solver refused for this Mac, with the way out, and offers no second installation', () => {
    show({
      tools: ['manta 1.6.0', 'samtools 1.23.1', 'fastp 0.24.0', 'seqkit'], installable: false, unproven: true,
      refused: [['manta 1.6.0'], ['samtools 1.23.1', 'fastp 0.24.0']],
    });
    expect(screen.getByText(
      'Not available for this Mac: manta 1.6.0. These cannot be installed together on this Mac: samtools 1.23.1, fastp 0.24.0. '
      + 'The workflow can run on the cloud. Run it here anyway and the steps that need a missing tool will fail.',
    )).toBeInTheDocument();
    expect(screen.queryByText(/Not every tool exists for a Mac/)).toBeNull();
    expect(screen.queryByRole('button', { name: 'Install and run' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Run anyway' })).toHaveFocus();
  });

  describe('with a step that this Mac cannot run', () => {
    const code = (id: string, title = 'Python Code') => ({ id, title, message: { key: 'issues.tools.linuxOnlySandbox' } });
    const says = (text: string) => screen.getByText((_, element) => element?.tagName === 'P' && element.textContent === text);

    it('says so beside the tools that can be installed', () => {
      show({ tools: ['seqkit'], unproven: true, linuxOnly: [code('a')] });
      expect(screen.getByRole('alertdialog', { name: 'This workflow needs 1 tool that is not installed' })).toBeInTheDocument();
      expect(screen.getByText(/^Install it now/)).toBeInTheDocument();
      expect(says(`Python Code: ${linuxOnly.message}`)).toBeInTheDocument();
      expect(screen.getByText('In a run here that step fails and the steps behind it do not run. It does not hold up the others.')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Install and run' })).toHaveFocus();
    });

    it('asks about these steps alone when nothing is left to install', () => {
      show({ tools: [], installable: false, linuxOnly: [code('a'), code('b', 'Clean table'), code('c')] });
      const dialog = screen.getByRole('alertdialog', { name: 'This workflow has 3 steps that cannot run on this Mac' });
      expect(says(`Clean table: ${linuxOnly.message}`)).toBeInTheDocument();
      // The two called Python Code share one line.
      expect(says(`Python Code: ${linuxOnly.message}`)).toBeInTheDocument();
      expect(dialog).not.toHaveTextContent('installed');
      expect(screen.getAllByRole('button').map(button => button.textContent)).toEqual(['Cancel', 'Run anyway']);
    });

    it('says it in Spanish', async () => {
      await setLanguage('es');
      show({ tools: [], installable: false, linuxOnly: [code('a')] });
      expect(screen.getByRole('alertdialog', { name: 'Este flujo de trabajo tiene 1 paso que no se puede ejecutar en este Mac' })).toBeInTheDocument();
      expect(says('Python Code: Este paso solo se ejecuta en Linux, porque su código se ejecuta en un entorno aislado que un Mac no tiene. '
        + 'Ejecuta el flujo de trabajo en la nube, o quita el paso.')).toBeInTheDocument();
    });
  });

  it('reads in Spanish', async () => {
    await setLanguage('es');
    show({ tools: ['fastp'] });
    expect(screen.getByRole('alertdialog', { name: 'Este flujo de trabajo necesita 1 herramienta que no está instalada' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Instalar y ejecutar' })).toBeInTheDocument();
  });
});
