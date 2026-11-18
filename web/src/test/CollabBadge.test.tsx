import { fireEvent, render, screen } from '@testing-library/react';
import { Provider } from 'jotai';
import { describe, expect, it } from 'vitest';

describe('CollabBadge i18n', () => {
  it('renders offline join-link status and menu actions from the active locale', async () => {
    const { default: CollabBadge } = await import('../collab/CollabBadge');
    const { setLanguage } = await import('../i18n');
    await setLanguage('es');

    render(
      <Provider>
        <CollabBadge
          enabled={false}
          connected={false}
          connecting={false}
          activeUsers={[]}
          currentWorkflowId="workflow-1"
          followingUserId={null}
          onToggleComments={() => undefined}
          onFollow={() => undefined}
          onOpenSettings={() => undefined}
          onCreateSession={() => undefined}
          onJoinSession={() => undefined}
          onLeaveSession={() => undefined}
          hasJoinLink
        />
      </Provider>,
    );

    const badge = screen.getByTitle('Colaboración: Enlace de colaboración listo');
    expect(screen.getByText('Unirse')).toBeInTheDocument();

    fireEvent.click(badge);

    expect(screen.getByText('Enlace de colaboración listo')).toBeInTheDocument();
    expect(screen.getByText('Modo sin conexión activo. Inicia una sala temporal o únete desde un enlace compartido de BioNodulo.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Crear enlace de colaboración' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Unirse a colaboración' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Comentarios' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Historial de versiones' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Registro de auditoría' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Ajustes de colaboración' })).toBeInTheDocument();
  });

  it('renders missing follow-user workflow labels from the active locale', async () => {
    const { default: CollabBadge } = await import('../collab/CollabBadge');
    const { setLanguage } = await import('../i18n');
    await setLanguage('es');

    render(
      <Provider>
        <CollabBadge
          enabled
          connected
          connecting={false}
          activeUsers={[]}
          liveUsers={[
            {
              session_id: 'session-owner',
              user_id: 'owner-1',
              name: 'Mika',
              color: '#0d9488',
              role: 'owner',
              workflow_id: 'workflow-1',
            },
            {
              session_id: 'session-ada',
              user_id: 'user-2',
              name: 'Ada',
              color: '#7c3aed',
              role: 'viewer',
              workflow_id: 'workflow-1',
            },
          ]}
          currentUserId="owner-1"
          currentSessionId="session-owner"
          currentWorkflowId="workflow-1"
          followingUserId={null}
          onToggleComments={() => undefined}
          onFollow={() => undefined}
          onOpenSettings={() => undefined}
          onCreateSession={() => undefined}
          onJoinSession={() => undefined}
          onLeaveSession={() => undefined}
        />
      </Provider>,
    );

    fireEvent.click(screen.getByTitle('Colaboración: Conectado'));

    expect(screen.getByText('Flujo de trabajo workflow-1')).toBeInTheDocument();
    expect(screen.queryByText('Workflow workflow-1')).not.toBeInTheDocument();
  });
});

describe('CollabBadge label', () => {
  const props = {
    activeUsers: [],
    currentWorkflowId: 'workflow-1',
    followingUserId: null,
    onToggleComments: () => undefined,
    onFollow: () => undefined,
    onOpenSettings: () => undefined,
    onCreateSession: () => undefined,
    onJoinSession: () => undefined,
    onLeaveSession: () => undefined,
  };

  it('says Offline, never Local, with a people icon, when no session is connected', async () => {
    const { default: CollabBadge } = await import('../collab/CollabBadge');
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');

    const { rerender } = render(<Provider><CollabBadge {...props} enabled={false} connected={false} connecting={false} /></Provider>);
    const badge = screen.getByTitle('Collaboration: Collaboration disabled');
    expect(badge.querySelector('.collab-badge-label')).toHaveTextContent('Offline');
    expect(badge.querySelector('svg')).not.toBeNull();
    expect(screen.queryByText('Local')).not.toBeInTheDocument();
    // The words take the text colour; the status colour is the dot's.
    expect(badge.style.color).toBe('var(--text)');

    rerender(<Provider><CollabBadge {...props} enabled connected={false} connecting={false} offline /></Provider>);
    expect(screen.getByTitle('Collaboration: Offline - changes saved locally').querySelector('.collab-badge-label')).toHaveTextContent('Offline');
  });

  it('says Live and how many are in the session once it is connected', async () => {
    const { default: CollabBadge } = await import('../collab/CollabBadge');
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    const user = (id: string) => ({ session_id: id, user_id: id, name: id, color: '#0d9488', role: 'editor' as const, workflow_id: 'workflow-1' });

    render(<Provider><CollabBadge {...props} enabled connected connecting={false} liveUsers={[user('a'), user('b'), user('c')]} /></Provider>);
    expect(screen.getByTitle('Collaboration: Connected').querySelector('.collab-badge-label')).toHaveTextContent('Live · 3');
  });
});
