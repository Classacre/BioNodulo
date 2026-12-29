import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const authMocks = vi.hoisted(() => ({
  fetchToken: vi.fn(),
  generateGuestName: vi.fn(() => 'Guest User'),
  isAuthTokenError: vi.fn((err: unknown) => Boolean(err && typeof err === 'object' && 'code' in err)),
  setAuthSession: vi.fn(),
}));

const loggingMock = vi.hoisted(() => ({
  logError: vi.fn(),
}));

vi.mock('../auth/guestAuth', () => authMocks);
vi.mock('../state/logging', () => loggingMock);

describe('AuthDialog i18n', () => {
  beforeEach(() => {
    authMocks.fetchToken.mockReset();
    authMocks.generateGuestName.mockReturnValue('Guest User');
    authMocks.isAuthTokenError.mockImplementation((err: unknown) => Boolean(err && typeof err === 'object' && 'code' in err));
    authMocks.setAuthSession.mockReset();
    loggingMock.logError.mockReset();
  });

  it('renders join controls from the active locale', async () => {
    const { default: AuthDialog } = await import('../collab/AuthDialog');
    const { setLanguage } = await import('../i18n');
    await setLanguage('es');

    render(
      <AuthDialog
        isOpen
        onLogin={() => undefined}
        onClose={() => undefined}
      />,
    );

    expect(screen.getByRole('dialog', { name: 'Unirse a la colaboración' })).toBeInTheDocument();
    expect(screen.getByText('Las demás personas de la sesión ven este nombre junto a tu puntero y tus comentarios.')).toBeInTheDocument();
    expect(screen.getByText('Tu nombre')).toBeInTheDocument();
    expect(screen.getByPlaceholderText('Por ejemplo, Ada')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Unirse' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Usar un nombre de invitado' })).toBeInTheDocument();
    // Nothing is claimed about how the session is secured.
    expect(screen.queryByText(/token/i)).not.toBeInTheDocument();
  });

  it('says it is for a new link when the person creates one', async () => {
    const { default: AuthDialog } = await import('../collab/AuthDialog');
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    render(<AuthDialog isOpen purpose="create" onLogin={() => undefined} onClose={() => undefined} />);
    expect(screen.getByRole('dialog', { name: 'Create collaboration link' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Create link' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Join' })).not.toBeInTheDocument();
  });

  it('renders known auth token failures from the active locale', async () => {
    const { default: AuthDialog } = await import('../collab/AuthDialog');
    const { setLanguage } = await import('../i18n');
    await setLanguage('es');
    authMocks.fetchToken.mockRejectedValueOnce({
      code: 'api_failed',
      status: 401,
      body: 'credenciales invalidas',
    });

    render(
      <AuthDialog
        isOpen
        onLogin={() => undefined}
        onClose={() => undefined}
      />,
    );

    await userEvent.click(screen.getByRole('button', { name: 'Unirse' }));

    expect(await screen.findByText('No se pudo autenticar (401): credenciales invalidas')).toBeInTheDocument();
  });

  it('renders missing auth token responses from the active locale', async () => {
    const { default: AuthDialog } = await import('../collab/AuthDialog');
    const { setLanguage } = await import('../i18n');
    await setLanguage('es');
    authMocks.fetchToken.mockRejectedValueOnce({ code: 'missing_token' });

    render(
      <AuthDialog
        isOpen
        onLogin={() => undefined}
        onClose={() => undefined}
      />,
    );

    await userEvent.click(screen.getByRole('button', { name: 'Unirse' }));

    expect(await screen.findByText('La respuesta de autenticación no incluyó token')).toBeInTheDocument();
  });

  it('starts the field with the name it is given', async () => {
    const { default: AuthDialog } = await import('../collab/AuthDialog');
    render(<AuthDialog isOpen name="Ada" onLogin={() => undefined} onClose={() => undefined} />);
    expect(screen.getByRole('textbox')).toHaveValue('Ada');
  });

  describe('for a room on another computer', () => {
    const base = 'https://a-very-long-made-up-name-of-a-tunnel.trycloudflare.com';
    const room = (onGuest = vi.fn()) => ({
      target: { workflowId: 'room-1', inviteToken: 'inv', host: { base, guest: null } }, name: 'Ada', onGuest,
    });
    const inLanguage = async (language: string) => {
      const { default: AuthDialog } = await import('../collab/AuthDialog');
      const { setLanguage } = await import('../i18n');
      await setLanguage(language);
      return AuthDialog;
    };

    it.each([
      ['en', "The room is on another person's computer: a-very-long-made-up-name-of-a-tunnel.trycloudflare.com. Your name is sent there when you join."],
      ['es', 'La sala está en el equipo de otra persona: a-very-long-made-up-name-of-a-tunnel.trycloudflare.com. Tu nombre se envía allí cuando te unes.'],
    ])('says so and names its address, as part of what the dialog is described by (%s)', async (language, sentence) => {
      const AuthDialog = await inLanguage(language);
      const { rerender } = render(<AuthDialog isOpen room={room()} onLogin={() => undefined} onClose={() => undefined} />);
      expect(screen.getByRole('dialog')).toHaveAccessibleDescription(expect.stringContaining(sentence));
      expect(authMocks.fetchToken).not.toHaveBeenCalled();
      rerender(<AuthDialog isOpen onLogin={() => undefined} onClose={() => undefined} />);
      expect(screen.queryByText(sentence)).not.toBeInTheDocument();
    });

    it.each([
      ['en', 'Join', 'No answer from a-very-long-made-up-name-of-a-tunnel.trycloudflare.com. The session may have ended. It also happens when one of the two apps shows "Temporary address": start that app again on its usual port and use a new link.'],
      ['es', 'Unirse', 'No hay respuesta de a-very-long-made-up-name-of-a-tunnel.trycloudflare.com. Puede que la sesión haya terminado. También ocurre cuando una de las dos aplicaciones muestra "Dirección temporal": vuelve a iniciar esa aplicación en su puerto habitual y usa un enlace nuevo.'],
    ])('says what may be the cause when that computer does not answer (%s)', async (language, join, message) => {
      const AuthDialog = await inLanguage(language);
      const onGuest = vi.fn();
      authMocks.fetchToken.mockRejectedValueOnce(new TypeError('Failed to fetch'));
      render(<AuthDialog isOpen room={room(onGuest)} onLogin={() => undefined} onClose={() => undefined} />);
      await userEvent.click(screen.getByRole('button', { name: join }));
      expect(await screen.findByRole('alert')).toHaveTextContent(message);
      expect(onGuest).not.toHaveBeenCalled();
      await inLanguage('en');
    });

    it('shows the reason that computer gave when it did answer', async () => {
      const AuthDialog = await inLanguage('en');
      authMocks.fetchToken.mockRejectedValueOnce({ code: 'api_failed', status: 403, body: 'A valid collaboration invite is required' });
      render(<AuthDialog isOpen room={room()} onLogin={() => undefined} onClose={() => undefined} />);
      await userEvent.click(screen.getByRole('button', { name: 'Join' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('Auth failed (403): A valid collaboration invite is required');
    });
  });

  it('logs swallowed auth join failures with stable scopes', async () => {
    const { default: AuthDialog } = await import('../collab/AuthDialog');
    const joinError = new Error('join failed');
    const guestError = new Error('guest failed');

    authMocks.fetchToken.mockRejectedValueOnce(joinError);
    const joinView = render(
      <AuthDialog
        isOpen
        onLogin={() => undefined}
        onClose={() => undefined}
      />,
    );

    await userEvent.click(screen.getByRole('button', { name: 'Join' }));

    expect(await screen.findByText('join failed')).toBeInTheDocument();
    expect(loggingMock.logError).toHaveBeenCalledWith('collab.auth.join', joinError);
    joinView.unmount();

    authMocks.fetchToken.mockRejectedValueOnce(guestError);
    render(
      <AuthDialog
        isOpen
        onLogin={() => undefined}
        onClose={() => undefined}
      />,
    );

    await userEvent.click(screen.getByRole('button', { name: 'Use a guest name' }));

    expect(await screen.findByText('guest failed')).toBeInTheDocument();
    expect(loggingMock.logError).toHaveBeenCalledWith('collab.auth.guest', guestError);
  });
});
