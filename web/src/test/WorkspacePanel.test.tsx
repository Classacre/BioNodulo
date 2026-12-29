import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getDefaultStore } from 'jotai';
import { configureWebsiteApi } from '../api/session';
import { clearToken, setAuthUser, setToken, type AuthUser } from '../auth/authStorage';
import { authUserAtom, cloudConfigAtom, type CloudConfig } from '../state/appAtoms';
import { cloudInviteSessionAtom } from '../auth/inviteSession';

const runtimeMock = vi.hoisted(() => ({ current: undefined as unknown }));
vi.mock('../mcp/runtime', () => ({ getMcpRuntime: () => runtimeMock.current }));

const dialogMocks = vi.hoisted(() => ({
  alertDialog: vi.fn(),
}));

const loggingMock = vi.hoisted(() => ({
  logError: vi.fn(),
}));

vi.mock('../components/ui', () => dialogMocks);
vi.mock('../state/logging', () => loggingMock);

describe('WorkspacePanel', () => {
  let fetchSpy: ReturnType<typeof vi.spyOn>;
  let originalLocalStorage: Storage;

  beforeEach(async () => {
    await import('../i18n');
    runtimeMock.current = undefined;
    getDefaultStore().set(cloudConfigAtom, null);
    getDefaultStore().set(cloudInviteSessionAtom, null);
    originalLocalStorage = window.localStorage;
    fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/api/workspace/root')) {
        return new Response(JSON.stringify({ root: '/analysis' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url.includes('/api/workspace/files')) {
        return new Response(JSON.stringify({
          path: '.',
          entries: [
            { name: 'reads', path: 'reads', type: 'directory' },
            { name: 'workflow.json', path: 'workflow.json', type: 'file', size: 2048 },
            { name: 'sample.fastq', path: 'sample.fastq', type: 'file', size: 512 },
          ],
        }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url.includes('/api/workspace/file')) {
        return new Response('{not valid json', {
          status: 200,
          headers: { 'Content-Type': 'text/plain' },
        });
      }
      return new Response('{}', {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });
    loggingMock.logError.mockReset();
  });

  afterEach(() => {
    runtimeMock.current = undefined;
    getDefaultStore().set(cloudConfigAtom, null);
    getDefaultStore().set(cloudInviteSessionAtom, null);
    Object.defineProperty(window, 'localStorage', {
      configurable: true,
      value: originalLocalStorage,
    });
    fetchSpy.mockRestore();
  });

  it('rejects old cloud rows and errors after an in-place MCP team A to B to A change', async () => {
    const { default: WorkspacePanel } = await import('../components/panels/WorkspacePanel');
    let finishA!: (response: Response) => void;
    let failB!: (error: Error) => void;
    const request = vi.fn()
      .mockImplementationOnce(() => new Promise<Response>(resolve => { finishA = resolve; }))
      .mockImplementationOnce(() => new Promise<Response>((_resolve, reject) => { failB = reject; }))
      .mockResolvedValue(Response.json({ success: true, data: [{ key: 'uploads/a/new', name: 'Current A', size: 1, url: 'https://files.example/current' }] }));
    const runtime = { teamId: 'a', request: (service: string, path: string, init: RequestInit) => path === '/files' ? request(service, path, init) : Promise.resolve(Response.json({})), host: { tool: vi.fn() }, openLink: vi.fn() };
    runtimeMock.current = runtime;
    const store = getDefaultStore();
    const config = (team: string) => ({ editorMode: true, user: { id: 'user' }, team: { id: team } } as CloudConfig);
    store.set(cloudConfigAtom, config('a'));
    render(<WorkspacePanel onClose={() => undefined} />);
    await waitFor(() => expect(request).toHaveBeenCalledTimes(1));
    act(() => { runtime.teamId = 'b'; store.set(cloudConfigAtom, config('b')); });
    await waitFor(() => expect(request).toHaveBeenCalledTimes(2));
    act(() => { runtime.teamId = 'a'; store.set(cloudConfigAtom, config('a')); });
    expect(await screen.findByText('Current A')).toBeInTheDocument();
    await act(async () => {
      finishA(Response.json({ success: true, data: [{ key: 'uploads/a/old', name: 'Retired A', size: 1, url: 'https://files.example/old' }] }));
      failB(new Error('Retired B error'));
    });
    expect(screen.queryByText('Retired A')).not.toBeInTheDocument();
    expect(screen.queryByText(/Retired B/)).not.toBeInTheDocument();
    expect(screen.getByText('Current A')).toBeInTheDocument();
    expect(loggingMock.logError).not.toHaveBeenCalled();
  });

  it('clears signed-link rows and the old download menu on account and guest changes', async () => {
    const { default: WorkspacePanel } = await import('../components/panels/WorkspacePanel');
    const store = getDefaultStore();
    const config = (user: string | null) => ({ editorMode: true,
      user: user ? { id: user } : null, team: user ? { id: 'a' } : null } as CloudConfig);
    const openLink = vi.fn();
    const request = vi.fn().mockResolvedValueOnce(Response.json({ success: true, data: [
      { key: 'uploads/a/secret', name: 'Private A filename', size: 1, url: 'https://files.example/private' },
    ] })).mockResolvedValue(Response.json({ success: true, data: [] }));
    runtimeMock.current = { teamId: 'a', request, host: { tool: vi.fn() }, openLink };
    store.set(cloudConfigAtom, config('a'));
    render(<WorkspacePanel onClose={() => undefined} />);
    const row = await screen.findByText('Private A filename');
    fireEvent.contextMenu(row, { clientX: 10, clientY: 10 });
    expect(screen.getByText('Download')).toBeInTheDocument();
    act(() => store.set(cloudConfigAtom, config('b')));
    expect(screen.queryByText('Private A filename')).not.toBeInTheDocument();
    expect(screen.queryByText('Download')).not.toBeInTheDocument();
    expect(openLink).not.toHaveBeenCalled();
    runtimeMock.current = undefined;
    act(() => store.set(cloudConfigAtom, config(null)));
    expect(screen.getByRole('button', { name: 'Upload' })).toBeDisabled();
    expect(screen.queryByText('Private A filename')).not.toBeInTheDocument();
  });

  it('renders the root as text and the file list labels from the active locale', async () => {
    const { default: WorkspacePanel } = await import('../components/panels/WorkspacePanel');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <WorkspacePanel
        onClose={() => undefined}
        onOpenSettings={() => undefined}
        onImportWorkflow={() => undefined}
      />,
    );

    await waitFor(() => expect(screen.getByText('workflow.json')).toBeInTheDocument());

    expect(screen.getByText('Archivos')).toBeInTheDocument();
    expect(screen.getByText('Raíz del espacio de trabajo')).toBeInTheDocument();
    expect(screen.getByText('/analysis')).toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    expect(screen.getByText('2,0 KB')).toBeInTheDocument();
    expect(screen.queryByText('2.0 KB')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Actualizar' })).toHaveAttribute('title', 'Actualizar');
    expect(screen.queryByRole('button', { name: 'Definir' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Predeterminado' })).not.toBeInTheDocument();
    expect(screen.getByTitle('Abrir ajustes')).toBeInTheDocument();

    expect(screen.getByText('reads').closest('.workspace-file-row')).toHaveAttribute('title', 'Doble clic para abrir; arrástrala a un campo de carpeta para usarla');
    expect(screen.getByText('workflow.json').closest('.workspace-file-row')).toHaveAttribute(
      'title',
      'Doble clic para previsualizar; arrastra al lienzo para importar',
    );
    expect(screen.getByText('sample.fastq').closest('.workspace-file-row')).toHaveAttribute(
      'title',
      'Doble clic para previsualizar; arrastra al lienzo para añadir como entrada',
    );

    fireEvent.click(screen.getByText('workflow.json'));

    expect(screen.getByText('1 seleccionado')).toBeInTheDocument();

    fireEvent.doubleClick(screen.getByText('workflow.json'));

    expect(await screen.findByRole('button', { name: 'Cargar como flujo de trabajo' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Cargar como workflow' })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Cargar como flujo de trabajo' }));

    await waitFor(() => expect(dialogMocks.alertDialog).toHaveBeenCalledWith('JSON de flujo de trabajo no válido'));
    expect(dialogMocks.alertDialog).not.toHaveBeenCalledWith('JSON de workflow no valido');
  });

  it('shows workspace listing failures instead of an empty directory and logs their scopes', async () => {
    const { default: WorkspacePanel } = await import('../components/panels/WorkspacePanel');
    const rootError = new TypeError('root unavailable');
    const filesError = new TypeError('files unavailable');

    fetchSpy.mockImplementation(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/api/workspace/root')) throw rootError;
      if (url.includes('/api/workspace/files')) throw filesError;
      return new Response('{}', {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });

    render(<WorkspacePanel onClose={() => undefined} />);

    await waitFor(() => expect(loggingMock.logError).toHaveBeenCalledWith('workspace.root.load', rootError));
    expect(loggingMock.logError).toHaveBeenCalledWith('workspace.files.load', filesError);
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not list workspace files.');
    expect(screen.queryByText('No files in this directory')).not.toBeInTheDocument();
  });

  it('uses cloud files only in editor mode without requesting local workspace endpoints', async () => {
    const { default: WorkspacePanel } = await import('../components/panels/WorkspacePanel');
    getDefaultStore().set(cloudConfigAtom, {
      editorMode: true, user: null, team: null,
      accountUrl: null, clerkPublishableKey: null, oauth: null,
    });
    fetchSpy.mockResolvedValue(new Response(JSON.stringify({ success: true, data: [] }), {
      status: 200, headers: { 'Content-Type': 'application/json' },
    }));
    render(<WorkspacePanel onClose={() => undefined} />);
    await waitFor(() => expect(screen.getByText('No cloud files yet.')).toBeInTheDocument());
    expect(screen.queryByText('Local')).not.toBeInTheDocument();
    expect(fetchSpy.mock.calls.some(([input]) => String(input).includes('/workspace/'))).toBe(false);
  });

  it('lists, presigns and verifies cloud files through the MCP host, and exposes upload keys for canvas drag', async () => {
    const { default: WorkspacePanel } = await import('../components/panels/WorkspacePanel');
    const tool = vi.fn(async () => ({}));
    const openLink = vi.fn().mockResolvedValue(undefined);
    const request = vi.fn(async (_surface: string, path: string, init: RequestInit = {}) => {
      if (path === '/files/presign') return Response.json({ success: true, data: { key: 'uploads/team-a/new.fastq', url: 'https://uploads.example/new', method: 'PUT' } });
      if (path === '/files/complete') return Response.json({ success: true, data: JSON.parse(String(init.body)) });
      return Response.json({ success: true, data: [
        { key: 'uploads/team-a/reads.fastq', name: 'reads.fastq', size: 3, source: 'upload', url: 'https://files.example/reads' },
        { key: 'uploads/team-a/pending.fastq', name: 'pending.fastq', size: 3, source: 'upload', verificationPending: true, url: '' },
      ] });
    });
    runtimeMock.current = { teamId: 'team-a', host: { tool }, request, openLink };
    const meta = document.createElement('meta');
    meta.name = 'bionodulo-upload-origins';
    meta.content = 'https://uploads.example';
    document.head.append(meta);
    fetchSpy.mockResolvedValue(new Response('', { status: 200 }));
    const completed = () => request.mock.calls.filter(([, path]) => path === '/files/complete').map(([, , init]) => JSON.parse(String(init?.body)));
    try {
      render(<WorkspacePanel onClose={() => undefined} />);
      const row = (await screen.findByText('reads.fastq')).closest('.workspace-file-row')!;
      const data = new Map<string, string>();
      fireEvent.dragStart(row, { dataTransfer: { setData: (type: string, value: string) => data.set(type, value), effectAllowed: '' } });
      expect(data.get('application/bionodulo-workspace-file')).toBe('uploads/team-a/reads.fastq');
      fireEvent.doubleClick(row);
      await waitFor(() => expect(openLink).toHaveBeenCalledWith('https://files.example/reads'));
      const pending = screen.getByText('pending.fastq').closest('.workspace-file-row')!;
      expect(pending).toHaveAttribute('draggable', 'false');
      fireEvent.doubleClick(pending);
      await waitFor(() => expect(completed()).toEqual([{ key: 'uploads/team-a/pending.fastq' }]));
      const input = screen.getByLabelText('Choose cloud files');
      fireEvent.change(input, { target: { files: [new File(['abc'], 'new.fastq', { type: 'application/octet-stream' })] } });
      await waitFor(() => expect(completed()).toEqual([{ key: 'uploads/team-a/pending.fastq' }, { key: 'uploads/team-a/new.fastq' }]));
      expect(request).toHaveBeenCalledWith('website', '/files', {});
      expect(request).toHaveBeenCalledWith('website', '/files/presign', expect.objectContaining({
        method: 'POST', body: JSON.stringify({ filename: 'new.fastq', contentType: 'application/octet-stream', size: 3 }),
      }));
      // The host's model-facing file tools are not the page's transport.
      expect(tool).not.toHaveBeenCalled();
      expect(fetchSpy).toHaveBeenCalledWith('https://uploads.example/new', expect.objectContaining({ method: 'PUT', credentials: 'omit', redirect: 'error' }));
      expect(fetchSpy.mock.calls.some(([input]) => String(input).includes('/workspace/'))).toBe(false);
    } finally { meta.remove(); }
  });

  it('reports MCP cloud listing failures without falling back to local workspace calls', async () => {
    const { default: WorkspacePanel } = await import('../components/panels/WorkspacePanel');
    const request = vi.fn().mockRejectedValue(new Error('Host disconnected'));
    runtimeMock.current = { teamId: 'team-a', request, host: { tool: vi.fn() }, openLink: vi.fn() };
    render(<WorkspacePanel onClose={() => undefined} />);
    await waitFor(() => expect(screen.getByText('Could not list cloud files. Reconnect the MCP host and retry.')).toBeInTheDocument());
    expect(screen.queryByText('Local')).not.toBeInTheDocument();
    expect(fetchSpy.mock.calls.some(([input]) => String(input).includes('/workspace/'))).toBe(false);
    fireEvent.click(screen.getByTitle('Refresh'));
    await waitFor(() => expect(request).toHaveBeenCalledTimes(2));
  });

  it('logs workspace preview failures with a stable scope', async () => {
    const { default: WorkspacePanel } = await import('../components/panels/WorkspacePanel');

    fetchSpy.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/api/workspace/root')) {
        return new Response(JSON.stringify({ root: '/analysis' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url.includes('/api/workspace/files')) {
        return new Response(JSON.stringify({
          path: '.',
          entries: [{ name: 'sample.fastq', path: 'sample.fastq', type: 'file', size: 512 }],
        }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url.includes('/api/workspace/file')) {
        return new Response('missing', {
          status: 404,
          statusText: 'Not Found',
          headers: { 'Content-Type': 'text/plain' },
        });
      }
      return new Response('{}', {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });

    render(<WorkspacePanel onClose={() => undefined} />);

    await waitFor(() => expect(screen.getByText('sample.fastq')).toBeInTheDocument());

    fireEvent.doubleClick(screen.getByText('sample.fastq'));

    await waitFor(() => expect(loggingMock.logError).toHaveBeenCalledWith('workspace.file.preview', expect.any(Error)));
    expect(screen.getByDisplayValue('Error loading file: 404')).toBeInTheDocument();
  });

  it('shows the shared network error text when a preview fails without an HTTP response', async () => {
    const { default: WorkspacePanel } = await import('../components/panels/WorkspacePanel');

    fetchSpy.mockImplementation(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/api/workspace/root')) {
        return new Response(JSON.stringify({ root: '/analysis' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url.includes('/api/workspace/files')) {
        return new Response(JSON.stringify({
          path: '.',
          entries: [{ name: 'sample.fastq', path: 'sample.fastq', type: 'file', size: 512 }],
        }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url.includes('/api/workspace/file')) {
        throw new TypeError('Failed to fetch');
      }
      return new Response('{}', {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });

    render(<WorkspacePanel onClose={() => undefined} />);

    await waitFor(() => expect(screen.getByText('sample.fastq')).toBeInTheDocument());

    fireEvent.doubleClick(screen.getByText('sample.fastq'));

    await waitFor(() => expect(screen.getByDisplayValue('Network error')).toBeInTheDocument());
  });

  it('renders file previews through the shared dialog primitive', async () => {
    const { default: WorkspacePanel } = await import('../components/panels/WorkspacePanel');

    render(<WorkspacePanel onClose={() => undefined} />);

    await waitFor(() => expect(screen.getByText('sample.fastq')).toBeInTheDocument());

    fireEvent.doubleClick(screen.getByText('sample.fastq'));

    const dialog = await screen.findByRole('dialog', { name: 'sample.fastq' });
    expect(dialog).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'Close' })).toBeInTheDocument();

    fireEvent.keyDown(dialog, { key: 'Escape' });

    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'sample.fastq' })).not.toBeInTheDocument());
  });

  it('shows the workspace root as read-only text and never writes it', async () => {
    const { default: WorkspacePanel } = await import('../components/panels/WorkspacePanel');

    render(<WorkspacePanel onClose={() => undefined} />);

    expect(await screen.findByText('/analysis')).toHaveAttribute('title', '/analysis');
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Set' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Default' })).not.toBeInTheDocument();
    expect(fetchSpy.mock.calls.some(([input, init]) => (
      String(input).includes('/workspace/root') && init?.method === 'POST'
    ))).toBe(false);
  });

  it.each([
    { host: 'Windows', separator: '\\', rootPath: '.' },
    { host: 'POSIX', separator: '/', rootPath: '' },
  ])('navigates $host relative folders and returns to the workspace root', async ({ separator, rootPath }) => {
    const { default: WorkspacePanel } = await import('../components/panels/WorkspacePanel');
    const listedPaths: string[] = [];
    let previewPath: string | null = null;
    const json = (data: unknown) => new Response(JSON.stringify(data), {
      status: 200, headers: { 'Content-Type': 'application/json' },
    });
    fetchSpy.mockImplementation(async (input: RequestInfo | URL) => {
      const url = new URL(String(input), 'http://localhost');
      if (url.pathname.endsWith('/workspace/root')) return json({ root: 'D:\\workspace' });
      const requestedPath = url.searchParams.get('path') ?? '';
      if (url.pathname.endsWith('/workspace/files')) {
        listedPaths.push(requestedPath);
        if (requestedPath === '') return json({ path: rootPath, entries: [{ name: 'reads', path: 'reads', type: 'directory' }] });
        if (requestedPath === 'reads') return json({ path: 'reads', entries: [{ name: 'nested', path: `reads${separator}nested`, type: 'directory' }] });
        if (requestedPath === 'reads/nested') return json({
          path: `reads${separator}nested`,
          entries: [{ name: 'sample.fastq', path: `reads${separator}nested${separator}sample.fastq`, type: 'file' }],
        });
        return new Response(JSON.stringify({ detail: 'Unexpected absolute or malformed path' }), { status: 400 });
      }
      if (url.pathname.endsWith('/workspace/file')) {
        previewPath = requestedPath;
        return new Response('fixture reads');
      }
      return json({});
    });

    render(<WorkspacePanel onClose={() => undefined} />);
    fireEvent.doubleClick(await screen.findByText('reads'));
    fireEvent.doubleClick(await screen.findByText('nested'));
    fireEvent.doubleClick(await screen.findByText('sample.fastq'));
    const dialog = await screen.findByRole('dialog', { name: 'sample.fastq' });
    await waitFor(() => expect(previewPath).toBe('reads/nested/sample.fastq'));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Close' }));
    const parentButton = screen.getByRole('button', { name: 'Go up' });
    expect(parentButton.querySelector('svg')).toBeInTheDocument();
    fireEvent.click(parentButton);
    await screen.findByText('nested');
    fireEvent.click(screen.getByRole('button', { name: 'Go up' }));
    await screen.findByText('reads');

    expect(listedPaths).toEqual(['', 'reads', 'reads/nested', 'reads', '']);
    expect(screen.queryByTitle('Go up')).not.toBeInTheDocument();
    expect(document.querySelector('.workspace-breadcrumb-path')).toHaveTextContent('/');
  });

  it('refresh reloads the root and relists the current folder with a relative path', async () => {
    const { default: WorkspacePanel } = await import('../components/panels/WorkspacePanel');
    render(<WorkspacePanel onClose={() => undefined} />);
    await screen.findByText('sample.fastq');
    const requested = (suffix: string) => fetchSpy.mock.calls
      .map(([input]) => new URL(String(input), 'http://localhost'))
      .filter(url => url.pathname.endsWith(suffix));

    expect(requested('/workspace/files').map(url => url.searchParams.get('path'))).toEqual(['']);
    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));
    await waitFor(() => expect(requested('/workspace/files').map(url => url.searchParams.get('path'))).toEqual(['', '']));
    expect(requested('/workspace/root')).toHaveLength(2);
  });

  it('shows API listing details and retries the failed relative directory', async () => {
    const { default: WorkspacePanel } = await import('../components/panels/WorkspacePanel');
    const listedPaths: string[] = [];
    let fail = true;
    const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), {
      status, headers: { 'Content-Type': 'application/json' },
    });
    fetchSpy.mockImplementation(async (input: RequestInfo | URL) => {
      const url = new URL(String(input), 'http://localhost');
      if (url.pathname.endsWith('/workspace/root')) return json({ root: 'D:\\workspace' });
      if (url.pathname.endsWith('/workspace/files')) {
        const requestedPath = url.searchParams.get('path') ?? '';
        listedPaths.push(requestedPath);
        if (!requestedPath) return json({ path: '.', entries: [{ name: 'locked', path: 'locked', type: 'directory' }] });
        if (fail) return json({ detail: 'Permission denied: locked' }, 403);
        return json({ path: 'locked', entries: [{ name: 'recovered.csv', path: 'locked\\recovered.csv', type: 'file' }] });
      }
      return json({});
    });

    render(<WorkspacePanel onClose={() => undefined} />);
    fireEvent.doubleClick(await screen.findByText('locked'));
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not list workspace files. Permission denied: locked');
    expect(screen.queryByText('No files in this directory')).not.toBeInTheDocument();
    fail = false;
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    await screen.findByText('recovered.csv');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(listedPaths).toEqual(['', 'locked', 'locked']);
  });

  describe('the Cloud tab of the desktop app', () => {
    const ada = { id: 'user_ada', name: 'Ada', color: '#123456', kind: 'account' as const };
    const READS = { key: 'uploads/team-a/reads.fastq', name: 'reads.fastq', size: 3, source: 'upload', url: 'https://files.example/reads' };
    const website = vi.fn();
    const desktop = (accountUrl: string | null): CloudConfig => ({
      editorMode: false, user: null, team: null, accountUrl, clerkPublishableKey: null, oauth: null,
    });
    const show = (user: AuthUser | null, accountUrl: string | null = 'https://website.test') => {
      const store = getDefaultStore();
      if (user) { setToken('ACCOUNT'); setAuthUser(user); }
      store.set(authUserAtom, user);
      store.set(cloudConfigAtom, desktop(accountUrl));
      configureWebsiteApi(accountUrl && `${accountUrl}/api`);
    };
    async function openCloudTab() {
      const { default: WorkspacePanel } = await import('../components/panels/WorkspacePanel');
      render(<WorkspacePanel onClose={() => undefined} />);
      fireEvent.click(screen.getByRole('tab', { name: 'Cloud' }));
    }

    beforeEach(() => {
      website.mockReset();
      website.mockResolvedValue(Response.json({ success: true, data: [READS] }));
      const local = fetchSpy.getMockImplementation()!;
      fetchSpy.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        return /website\.test|files\.example|storage\.example/.test(url) ? website(url, init) : local(input, init);
      });
    });
    afterEach(() => {
      configureWebsiteApi(null);
      getDefaultStore().set(authUserAtom, null);
    });

    it.each<[string, AuthUser | null, string | null]>([
      ['a person who only gave a name', { ...ada, kind: 'guest' }, 'https://website.test'],
      ['nobody', null, 'https://website.test'],
      ['an account without the address of a website', ada, null],
    ])('is not there for %s, and no file can be sent', async (_who, user, accountUrl) => {
      const { default: WorkspacePanel } = await import('../components/panels/WorkspacePanel');
      show(user, accountUrl);
      render(<WorkspacePanel onClose={() => undefined} />);
      const row = await screen.findByText('sample.fastq');
      expect(screen.queryByRole('tab')).not.toBeInTheDocument();
      fireEvent.contextMenu(row);
      expect(screen.queryByText('Send to cloud')).not.toBeInTheDocument();
      expect(website).not.toHaveBeenCalled();
    });

    it('comes with the configuration, lists the team\'s files and goes with the account', async () => {
      const { default: WorkspacePanel } = await import('../components/panels/WorkspacePanel');
      show(ada);
      getDefaultStore().set(cloudConfigAtom, null);
      render(<WorkspacePanel onClose={() => undefined} />);
      await screen.findByText('sample.fastq');
      expect(screen.queryByRole('tab')).not.toBeInTheDocument();
      act(() => getDefaultStore().set(cloudConfigAtom, desktop('https://website.test')));
      fireEvent.click(screen.getByRole('tab', { name: 'Cloud' }));
      expect(await screen.findByText('reads.fastq')).toBeInTheDocument();
      expect(website).toHaveBeenCalledExactlyOnceWith('https://website.test/api/files', expect.objectContaining({
        headers: expect.objectContaining({ Authorization: 'Bearer ACCOUNT' }),
      }));
      act(() => { clearToken(); getDefaultStore().set(authUserAtom, null); });
      expect(screen.queryByText('reads.fastq')).not.toBeInTheDocument();
      expect(screen.queryByRole('tab')).not.toBeInTheDocument();
    });

    it('lets an uploaded cloud file be dragged onto the canvas, for a run in the cloud, and no output of a run', async () => {
      show(ada);
      website.mockResolvedValue(Response.json({ success: true, data: [READS, { ...READS, key: 'team-a/run-1/report.html', name: 'report.html', source: 'output' }] }));
      await openCloudTab();
      const row = (await screen.findByText('reads.fastq')).closest('.workspace-file-row')!;
      expect(row).toHaveAttribute('draggable', 'true');
      expect(row).toHaveAttribute('title', 'Drag onto the canvas to use as an input file; double-click to download');
      const setData = vi.fn();
      fireEvent.dragStart(row, { dataTransfer: { setData, effectAllowed: '' } });
      expect(setData).toHaveBeenCalledWith('application/bionodulo-workspace-file', READS.key);
      const output = screen.getByText('report.html').closest('.workspace-file-row')!;
      expect(output).toHaveAttribute('draggable', 'false');
      expect(output).toHaveAttribute('title', 'Download');
    });

    it('lets it be dragged in the hosted editor', async () => {
      const { default: WorkspacePanel } = await import('../components/panels/WorkspacePanel');
      getDefaultStore().set(authUserAtom, ada);
      getDefaultStore().set(cloudConfigAtom, { ...desktop(null), editorMode: true });
      fetchSpy.mockResolvedValue(Response.json({ success: true, data: [READS] }));
      render(<WorkspacePanel onClose={() => undefined} />);
      const row = (await screen.findByText('reads.fastq')).closest('.workspace-file-row')!;
      expect(row).toHaveAttribute('draggable', 'true');
      expect(row).toHaveAttribute('title', 'Drag onto the canvas to use as an input file; double-click to download');
    });

    describe('in Spanish', () => {
      beforeEach(async () => {
        const { default: i18n } = await import('../i18n');
        const { default: es } = await import('../i18n/locales/es');
        i18n.addResourceBundle('es', 'translation', es);
        await i18n.changeLanguage('es');
      });
      afterEach(async () => { await (await import('../i18n')).default.changeLanguage('en'); });

      const listing = [{ ...READS, url: undefined }, { ...READS, key: 'uploads/team-a/late', name: 'late.fastq', verificationPending: true }];

      it.each(['the hosted editor', 'the MCP window'])('says in %s that a file came without a link', async place => {
        const { default: WorkspacePanel } = await import('../components/panels/WorkspacePanel');
        const openLink = vi.fn();
        if (place === 'the MCP window') {
          runtimeMock.current = { teamId: 'team-a', request: async () => Response.json({ success: true, data: listing }), host: { tool: vi.fn() }, openLink };
        }
        getDefaultStore().set(authUserAtom, ada);
        getDefaultStore().set(cloudConfigAtom, { ...desktop(null), editorMode: true });
        fetchSpy.mockResolvedValue(Response.json({ success: true, data: listing }));
        render(<WorkspacePanel onClose={() => undefined} />);
        fireEvent.doubleClick(await screen.findByText('reads.fastq'));
        expect(await screen.findByText('No hay un enlace de descarga disponible para este archivo.')).toBeInTheDocument();
        expect(openLink).not.toHaveBeenCalled();
      });

      it('names the upload and what is still to be verified', async () => {
        const { default: WorkspacePanel } = await import('../components/panels/WorkspacePanel');
        getDefaultStore().set(authUserAtom, ada);
        getDefaultStore().set(cloudConfigAtom, { ...desktop(null), editorMode: true });
        fetchSpy.mockResolvedValue(Response.json({ success: true, data: listing }));
        render(<WorkspacePanel onClose={() => undefined} />);
        const late = (await screen.findByText('late.fastq')).closest('.workspace-file-row')!;
        expect(screen.getByRole('button', { name: 'Subir' })).toBeEnabled();
        expect(late).toHaveTextContent('Verificación pendiente');
        expect(late).toHaveAttribute('title', 'La subida necesita verificación; haz doble clic para reintentar');
        expect(screen.getByText('reads.fastq').closest('.workspace-file-row'))
          .toHaveAttribute('title', 'Arrastra al lienzo para usarlo como archivo de entrada; doble clic para descargar');
        fireEvent.contextMenu(late, { clientX: 1, clientY: 1 });
        expect(screen.getByText('Verificar subida')).toBeInTheDocument();
      });
    });

    it.each<[string, () => Promise<Response>, string]>([
      ['there is no connection', () => Promise.reject(new TypeError('Failed to fetch')), 'BioNodulo Cloud does not answer.'],
      ['the website fails', async () => Response.json({ success: false, error: 'x' }, { status: 500 }), 'BioNodulo Cloud does not answer.'],
      ['the sign-in is refused', async () => Response.json({ success: false, error: 'x' }, { status: 401 }), 'BioNodulo Cloud does not accept this sign-in. Sign out and sign in again.'],
      ['the person has no team', async () => Response.json({ success: false, error: 'x' }, { status: 404 }), 'This account has no team yet. Create one on the website, then try again.'],
    ])('says why there is no list when %s', async (_when, answer, text) => {
      show(ada);
      website.mockImplementation(answer);
      await openCloudTab();
      expect(await screen.findByText(text)).toBeInTheDocument();
      expect(screen.queryByText('No cloud files yet.')).not.toBeInTheDocument();
      website.mockResolvedValue(Response.json({ success: true, data: [READS] }));
      fireEvent.click(screen.getByTitle('Refresh'));
      expect(await screen.findByText('reads.fastq')).toBeInTheDocument();
      expect(screen.queryByText(text)).not.toBeInTheDocument();
    });

    it('names the other way when the storage does not let this window send a file', async () => {
      show(ada);
      await openCloudTab();
      await screen.findByText('reads.fastq');
      website.mockImplementation(async (url: string) => {
        if (url.endsWith('/files/presign')) return Response.json({ success: true, data: { key: 'uploads/team-a/new', url: 'https://storage.example/put', method: 'PUT' } });
        throw new TypeError('Failed to fetch');
      });
      const choose = (name: string) => fireEvent.change(screen.getByLabelText('Choose cloud files'), { target: { files: [new File(['abc'], name)] } });
      choose('new.csv');
      expect(await screen.findByText('This window could not send the file. Put it into the workspace folder, then right-click it under Local and choose Send to cloud.')).toBeInTheDocument();
      // A website that does not answer is another matter.
      website.mockRejectedValue(new TypeError('Failed to fetch'));
      choose('second.csv');
      expect(await screen.findByText('BioNodulo Cloud does not answer.')).toBeInTheDocument();
    });
  });
});
