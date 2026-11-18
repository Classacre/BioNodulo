import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import { Provider } from 'jotai';

// The editor must not offer controls whose backend routes are gone: the HPC
// panel and its settings, package removal, a writable workspace root and
// Save as template all answered errors or did nothing.

const json = (data: unknown) => new Response(JSON.stringify(data), {
  status: 200,
  headers: { 'Content-Type': 'application/json' },
});

describe('controls removed with their backend routes', () => {
  let fetchSpy: ReturnType<typeof vi.spyOn>;
  let requests: Array<{ url: string; method: string }>;

  beforeEach(async () => {
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    requests = [];
    fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      requests.push({ url, method: init?.method ?? 'GET' });
      if (url.includes('/api/manager/environments')) {
        return json({
          environments: [{
            id: 'env-1', name: 'rna env', path: '/envs/rna', package_count: 1, ready: true, status: 'ready',
            packages: [{ name: 'fastqc', version: '0.12.1' }],
          }],
        });
      }
      if (url.includes('/api/workspace/root')) return json({ root: '/analysis' });
      if (url.includes('/api/workspace/files')) return json({ path: '.', entries: [] });
      if (url.includes('/api/workflow_templates')) return json({ templates: [] });
      return json({});
    });
  });

  afterEach(() => {
    fetchSpy.mockRestore();
  });

  it('the rail has no HPC button and the Ctrl+5 binding is gone', async () => {
    const { default: LeftRail } = await import('../components/layout/LeftRail');
    const { getKeybindingsSnapshot } = await import('../state/keybindings');
    const { installTestCommands } = await import('./helpers/commands');
    const commands = installTestCommands();
    onTestFinished(commands.dispose);

    render(<Provider><LeftRail active={null} /></Provider>);

    expect(screen.getByRole('button', { name: /^Workspace/ })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /HPC/i })).not.toBeInTheDocument();
    const bindings = getKeybindingsSnapshot();
    expect(bindings.length).toBeGreaterThan(0);
    expect(bindings.some(binding => binding.id === 'rail.hpc')).toBe(false);
    expect(bindings.some(binding => binding.bindings.includes('Ctrl+5'))).toBe(false);
  });

  it('a stored shortcut override for the removed HPC command is ignored', async () => {
    localStorage.setItem('bionodulo.keybindings.v1', JSON.stringify({ 'rail.hpc': 'Ctrl+9', 'rail.nodes': 'Ctrl+8' }));
    try {
      vi.resetModules();
      const { getKeybindingsSnapshot } = await import('../state/keybindings');
      const { installAppCommands } = await import('../commands/definitions');
      const uninstall = installAppCommands();
      try {
        const snapshot = getKeybindingsSnapshot();
        expect(snapshot.some(binding => binding.id === 'rail.hpc')).toBe(false);
        expect(snapshot.some(binding => binding.bindings.includes('Ctrl+9'))).toBe(false);
        expect(snapshot.find(binding => binding.id === 'rail.nodes')?.binding).toBe('Ctrl+8');
      } finally {
        uninstall();
      }
    } finally {
      localStorage.removeItem('bionodulo.keybindings.v1');
      vi.resetModules();
    }
  });

  it('the Settings panel has no HPC section and finds no HPC rows', async () => {
    const { default: SettingsPanel } = await import('../components/panels/SettingsPanel');
    const { DEFAULT_SETTINGS } = await import('../settings/schema');

    render(<SettingsPanel onClose={() => undefined} />);

    expect(screen.getByRole('navigation', { name: 'Settings sections' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /HPC/i })).not.toBeInTheDocument();
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search settings' }), { target: { value: 'slurm' } });
    expect(screen.getByText('No settings match "slurm"')).toBeInTheDocument();
    expect(Object.keys(DEFAULT_SETTINGS).filter(key => key.startsWith('bionodulo.hpc.'))).toEqual([]);
  });

  it('the environment panel lists packages without a remove action', async () => {
    const { default: EnvironmentPanel } = await import('../components/panels/EnvironmentPanel');

    render(<EnvironmentPanel onClose={() => undefined} />);
    await waitFor(() => expect(screen.getByText('rna env')).toBeInTheDocument());
    fireEvent.click(screen.getByTitle('Show packages'));

    expect(screen.getByText(/fastqc/)).toBeInTheDocument();
    expect(screen.queryByTitle(/^Remove/)).not.toBeInTheDocument();
    expect(requests.some(request => request.url.includes('/remove'))).toBe(false);
  });

  it('the workspace panel shows the root as text and offers no way to post it', async () => {
    const { default: WorkspacePanel } = await import('../components/panels/WorkspacePanel');

    render(<WorkspacePanel onClose={() => undefined} />);

    expect(await screen.findByText('/analysis')).toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Refresh' })).toBeInTheDocument();
    expect(requests.filter(request => request.url.includes('/workspace/root')).every(request => request.method === 'GET')).toBe(true);
  });

  it('the templates dialog has no Save as template control', async () => {
    const { default: TemplatesPanel } = await import('../components/panels/TemplatesPanel');

    render(<TemplatesPanel onClose={() => undefined} onLoadTemplate={() => undefined} />);

    await screen.findByRole('dialog', { name: 'Templates' });
    expect(screen.queryByRole('button', { name: /^Save/ })).not.toBeInTheDocument();
    expect(requests.some(request => request.url.includes('/collab/templates'))).toBe(false);
  });

  it('the website client no longer exports a guest run submission', async () => {
    const website = await import('../api/website');
    expect('submitCloudGuestRun' in website).toBe(false);
  });
});
