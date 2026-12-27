import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const apiMocks = vi.hoisted(() => ({
  apiDelete: vi.fn(),
  apiGet: vi.fn(),
  apiPost: vi.fn(),
}));

const toastMock = vi.hoisted(() => ({
  info: vi.fn(),
  success: vi.fn(),
}));

const loggingMock = vi.hoisted(() => ({
  logError: vi.fn(),
}));

vi.mock('../api/client', () => apiMocks);
vi.mock('../components/ui', () => ({
  toast: toastMock,
}));
vi.mock('../state/logging', () => loggingMock);

describe('ShareDialog i18n', () => {
  beforeEach(() => {
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: {
        writeText: vi.fn().mockResolvedValue(undefined),
      },
    });
    apiMocks.apiDelete.mockReset();
    apiMocks.apiGet.mockReset();
    apiMocks.apiPost.mockReset();
    loggingMock.logError.mockReset();
    toastMock.info.mockReset();
    toastMock.success.mockReset();
  });

  /** A session is on, with an invitation made for this workflow. */
  async function inSession(invite: { workflowId: string; inviteToken: string } | null = null, publicBaseUrl: string | null = null) {
    const { collabSessionAtom, IDLE_COLLAB_SESSION } = await import('../state/collabSession');
    getDefaultStore().set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active', invite, publicBaseUrl });
    return () => getDefaultStore().set(collabSessionAtom, IDLE_COLLAB_SESSION);
  }

  it('names the places with a typed password before the link is made, and no value', async () => {
    const { default: ShareDialog } = await import('../collab/ShareDialog');
    const { setLanguage } = await import('../i18n');
    const { openWorkflowAtom } = await import('../state/openTab');
    apiMocks.apiGet.mockResolvedValue({ shares: [] });
    await setLanguage('en');
    const step = (id: string, params: Record<string, unknown>) => ({ id, type: 's3_download', position: [0, 0] as [number, number], params, ui: { title: `Fetch ${id}` } });
    const show = (...nodes: ReturnType<typeof step>[]) => act(() => {
      getDefaultStore().set(openWorkflowAtom, { id: 'workflow-1', version: '2.0', app: 'bionodulo', name: 'W', description: '', nodes, edges: [], outputs: {} });
    });
    show(step('one', { secret_key: 'typed-by-hand' }), step('two', { secret_key: 'credential://mine' }));
    render(<ShareDialog workflowId="workflow-1" isOpen onClose={() => undefined} />);
    await screen.findByText('No shares yet');

    const note = screen.getByRole('note');
    expect(note).toHaveTextContent('This workflow holds a password (Fetch one: ');
    expect(note).toHaveTextContent('Everyone who opens the link can read it');
    expect(note).not.toHaveTextContent('typed-by-hand');
    expect(screen.getByRole('button', { name: 'Create link' })).toBeInTheDocument();
    // Taken out while the dialog is open.
    show(step('one', { secret_key: '' }));
    expect(screen.queryByRole('note')).toBeNull();
    act(() => getDefaultStore().set(openWorkflowAtom, null));
  });

  it('renders offline room-link copy from the active locale', async () => {
    const { default: ShareDialog } = await import('../collab/ShareDialog');
    const { setLanguage } = await import('../i18n');

    apiMocks.apiGet.mockResolvedValue({ shares: [] });
    await setLanguage('es');

    render(
      <ShareDialog
        workflowId="workflow-1"
        isOpen
        onClose={() => undefined}
      />,
    );

    expect(screen.getByRole('dialog', { name: 'Compartir flujo de trabajo' })).toBeInTheDocument();
    expect(screen.queryByRole('dialog', { name: 'Compartir workflow' })).not.toBeInTheDocument();
    expect(screen.getByText('La colaboración está sin conexión. Crea una sala temporal antes de compartir este flujo de trabajo.')).toBeInTheDocument();
    expect(screen.queryByText('La colaboracion esta sin conexion. Crea una sala temporal antes de compartir este workflow.')).not.toBeInTheDocument();
    expect(screen.getByPlaceholderText('Usuario o email')).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Invitar' })).toBeDisabled();
    expect(screen.getByText('Enlace de sala de colaboración')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Crear enlace' })).toBeEnabled();
    expect(screen.getByText('Crea una sala temporal de colaboración para generar un enlace compartible.')).toBeInTheDocument();
    expect(screen.getByText('Este enlace local solo funciona en esta máquina o LAN. Usa un túnel Cloudflare/ngrok o una URL alojada para colaboradores externos.')).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText('Sin compartidos todavía')).toBeInTheDocument());
  });

  it('uses the shared dialog primitive dismissal behavior', async () => {
    const { default: ShareDialog } = await import('../collab/ShareDialog');
    const onClose = vi.fn();

    apiMocks.apiGet.mockResolvedValue({ shares: [] });

    const { rerender } = render(
      <ShareDialog
        workflowId="workflow-1"
        isOpen
        onClose={onClose}
      />,
    );

    const dialog = screen.getByRole('dialog', { name: 'Share workflow' });
    expect(dialog).toHaveAttribute('aria-modal', 'true');

    fireEvent.keyDown(dialog, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);

    rerender(
      <ShareDialog
        workflowId="workflow-1"
        isOpen
        onClose={onClose}
      />,
    );

    fireEvent.click(dialog.parentElement as HTMLElement);
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it('renders active shares and copy feedback from the active locale', async () => {
    const { default: ShareDialog } = await import('../collab/ShareDialog');
    const { setLanguage } = await import('../i18n');

    apiMocks.apiGet.mockResolvedValue({
      shares: [
        { id: 'share-0', user_id: 'host-1', name: 'Host', role: 'owner' },
        { id: 'share-1', user_id: 'user-1', name: 'Mika', role: 'viewer' },
      ],
    });
    await setLanguage('es');
    const endSession = await inSession({ workflowId: 'workflow-1', inviteToken: 'invite-token' }, 'https://bionodulo.example/');

    render(
      <ShareDialog
        workflowId="workflow-1"
        isOpen
        onClose={() => undefined}
      />,
    );

    await waitFor(() => expect(screen.getByText('Mika')).toBeInTheDocument());

    expect(screen.getByRole('option', { name: 'Editor' })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'Lector' })).toBeInTheDocument();
    expect(screen.getByText('Compartido con')).toBeInTheDocument();
    expect(screen.getAllByText('Lector')).toHaveLength(2);
    // The person who opened the room is named as its owner, and only the share can be taken back.
    expect(screen.getByText('Administrador')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: 'Revocar' })).toHaveLength(1);
    expect(screen.getByText('Los enlaces funcionan mientras este servidor BioNodulo esté ejecutándose. Detén la app para invalidar enlaces temporales.')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Copiar' }));

    await waitFor(() => expect(toastMock.success).toHaveBeenCalledWith('Enlace de colaboración copiado'));
    expect(navigator.clipboard.writeText).toHaveBeenCalledWith('https://bionodulo.example/?workflow=workflow-1&invite=invite-token');
    endSession();
  });

  it('asks the session for a link, and shows the one made for this workflow once it is there', async () => {
    const { default: ShareDialog } = await import('../collab/ShareDialog');
    const { collabRequestsAtom, collabSessionAtom, IDLE_COLLAB_SESSION } = await import('../state/collabSession');
    const { setLanguage } = await import('../i18n');
    apiMocks.apiGet.mockResolvedValue({ shares: [] });
    await setLanguage('en');
    const store = getDefaultStore();
    store.set(collabRequestsAtom, []);

    render(<ShareDialog workflowId="workflow-1" isOpen onClose={() => undefined} />);
    fireEvent.click(screen.getByRole('button', { name: 'Create link' }));
    expect(store.get(collabRequestsAtom)).toEqual([{ type: 'create' }]);

    // A link made for another workflow is not this one's.
    act(() => store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active', cloudLink: { workflowId: 'other', link: 'https://cloud.example/other', id: 'invite' } }));
    expect(screen.getByRole('button', { name: 'Create link' })).toBeInTheDocument();
    act(() => store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active', cloudLink: { workflowId: 'workflow-1', link: 'https://cloud.example/mine', id: 'invite' } }));
    expect(screen.getByText('https://cloud.example/mine')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Copy' })).toBeInTheDocument();
    store.set(collabSessionAtom, IDLE_COLLAB_SESSION);
    store.set(collabRequestsAtom, []);
  });

  it('logs swallowed share API failures with stable scopes', async () => {
    const { default: ShareDialog } = await import('../collab/ShareDialog');
    const refreshError = new Error('shares unavailable');
    const shareError = new Error('share failed');
    const revokeError = new Error('revoke failed');

    apiMocks.apiGet
      .mockRejectedValueOnce(refreshError)
      .mockResolvedValueOnce({ shares: [{ id: 'share-1', user_id: 'user-1', name: 'Mika', role: 'viewer' }] })
      .mockResolvedValueOnce({ shares: [{ id: 'share-1', user_id: 'user-1', name: 'Mika', role: 'viewer' }] });
    apiMocks.apiPost.mockRejectedValueOnce(shareError);
    apiMocks.apiDelete.mockRejectedValueOnce(revokeError);
    const endSession = await inSession();

    const { rerender } = render(
      <ShareDialog
        workflowId="workflow-1"
        isOpen
        onClose={() => undefined}
      />,
    );

    await waitFor(() => expect(loggingMock.logError).toHaveBeenCalledWith('collab.shareDialog.refresh', refreshError));

    rerender(
      <ShareDialog
        workflowId="workflow-2"
        isOpen
        onClose={() => undefined}
      />,
    );

    await waitFor(() => expect(screen.getByText('Mika')).toBeInTheDocument());

    fireEvent.change(screen.getByPlaceholderText('User ID or email'), { target: { value: 'new-user' } });
    fireEvent.click(screen.getByRole('button', { name: 'Invite' }));
    await waitFor(() => expect(loggingMock.logError).toHaveBeenCalledWith('collab.shareDialog.create', shareError));

    fireEvent.click(screen.getByRole('button', { name: 'Revoke' }));
    await waitFor(() => expect(loggingMock.logError).toHaveBeenCalledWith('collab.shareDialog.revoke', revokeError));
    endSession();
  });
  it('names the people a workflow is shared with as the session knows them, not by their ids', async () => {
    const { default: ShareDialog } = await import('../collab/ShareDialog');
    const { setLanguage } = await import('../i18n');
    const { authUserAtom } = await import('../state/appAtoms');
    const { collabPresenceAtom } = await import('../state/collabSession');
    await setLanguage('en');
    const leave = await inSession();
    const store = getDefaultStore();
    store.set(authUserAtom, { id: 'u_b0eb020ba0144b549f2bbc0be3d866bb', name: 'Ada Host', color: '#123456' });
    store.set(collabPresenceAtom, [{
      session_id: 's-grace', user_id: 'u_grace', name: 'Grace Guest', color: '#0d9488', role: 'editor', workflow_id: 'workflow-1',
    }]);
    apiMocks.apiGet.mockResolvedValue({ shares: [
      { id: 's1', user_id: 'u_b0eb020ba0144b549f2bbc0be3d866bb', role: 'owner' },
      { id: 's2', user_id: 'u_grace', role: 'editor' },
      { id: 's3', user_id: 'u_away_person_1234', role: 'viewer' },
    ] });

    render(<ShareDialog workflowId="workflow-1" isOpen onClose={() => undefined} />);

    expect(await screen.findByText('Ada Host (You)')).toBeInTheDocument();
    expect(screen.getByText('Grace Guest')).toBeInTheDocument();
    expect(screen.getByText('Someone not in the session (u_away_per)')).toBeInTheDocument();
    expect(screen.queryByText(/u_b0eb020ba0144b549f2bbc0be3d866bb/)).toBeNull();
    // The role is picked with the app's own select.
    expect(screen.getByRole('combobox', { name: 'Role' })).not.toHaveAttribute('style');
    store.set(authUserAtom, null);
    store.set(collabPresenceAtom, []);
    leave();
  });
});
