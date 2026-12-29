import React, { useState, useCallback, useRef } from 'react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import { setAuthSession, type AuthSession } from '../auth/authStorage';
import { fetchToken, generateGuestName, isAuthTokenError } from '../auth/guestAuth';
import { logError } from '../state/logging';
import Dialog from '../components/ui/Dialog';
import type { CollabLinkTarget } from './shareLinks';
import '../i18n/locales/en-surfaces/collab';

interface AuthDialogProps {
  isOpen: boolean;
  /** What the name is asked for: the person creates a link, or joins a session. */
  purpose?: 'create' | 'join';
  /** The name the field starts with. */
  name?: string;
  onLogin: (name: string) => void;
  onClose: () => void;
  /**
   * Cloud mode: the name field alone is enough (no local auth backend), and a
   * "Log in" action may be offered — signing in keeps the user in the same
   * workflow (in-page Clerk modal), so joining resumes automatically.
   */
  cloud?: boolean;
  onLoginWithAccount?: () => void;
  /**
   * A room on another machine: the name is asked for its host, which issues
   * the token. That session is handed on and never stored: the sign-in of this
   * browser stays what it was.
   */
  room?: {
    target: CollabLinkTarget;
    /** The name the field starts with. Nothing is sent before the person joins. */
    name: string;
    /** Who the person is there already, from an earlier opening of the link: no name is asked for. */
    known?: AuthSession | null;
    onGuest: (target: CollabLinkTarget, guest: AuthSession) => void;
  };
}

/** The address of the machine a room is on, as a person reads it. */
const hostName = (target: CollabLinkTarget) => (target.host ? new URL(target.host.base).host : '');

function authTokenErrorMessage(err: unknown, fallbackKey: string, t: TFunction, target?: CollabLinkTarget): string {
  if (isAuthTokenError(err)) {
    if (err.code === 'missing_token') {
      return t('collab.authResponseMissingToken');
    }
    return t('collab.authFailedWithStatus', { status: err.status, body: err.body });
  }
  // The browser got no answer it may read, and says no more than that: the
  // machine is gone, or it refuses an app that is not on the usual port.
  if (target) return t('collab.authHostNoAnswer', { host: hostName(target) });
  return err instanceof Error ? err.message : t(fallbackKey);
}

// Mounted only while open, so every opening starts with an empty form.
const AuthDialog: React.FC<AuthDialogProps> = ({ isOpen, ...props }) => (isOpen ? <OpenAuthDialog {...props} /> : null);

// Drawn by the shared dialog shell, so it takes its place on the dialog stack:
// opened from the Share dialog it sits above it, owns Escape and focus until
// it closes, and gives focus back to what opened it.
const OpenAuthDialog: React.FC<Omit<AuthDialogProps, 'isOpen'>> = ({
  purpose = 'join', onLogin, onClose, cloud = false, onLoginWithAccount, room, name: startName = '',
}) => {
  const { t } = useTranslation();
  const [name, setName] = useState(room?.name ?? startName);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const nameRef = useRef<HTMLInputElement>(null);
  const joinRef = useRef<HTMLButtonElement>(null);

  const signIn = useCallback(async (displayName: string, scope: 'join' | 'guest') => {
    setIsLoading(true);
    setError(null);
    try {
      if (room) {
        room.onGuest(room.target, await fetchToken(displayName, room.target));
        return;
      }
      // The hosted editor has no sign-in of its own: the name is the identity
      // and the caller completes the invitation with it.
      if (!cloud) setAuthSession(await fetchToken(displayName));
      onLogin(displayName);
    } catch (err) {
      logError(`collab.auth.${scope}`, err);
      setError(authTokenErrorMessage(err, scope === 'join' ? 'collab.authJoinError' : 'collab.authGuestJoinError', t, room?.target));
    } finally {
      setIsLoading(false);
    }
  }, [cloud, onLogin, room, t]);
  const known = room?.known ?? null;
  const handleJoin = async () => {
    if (room && known) room.onGuest(room.target, known);
    else await signIn(name.trim() || generateGuestName(), 'join');
  };
  const handleGuest = () => signIn(generateGuestName(), 'guest');
  const creating = purpose === 'create';

  return (
    <Dialog
      title={creating ? t('collab.authCreateTitle') : t('collab.authJoinTitle')}
      onClose={onClose}
      size="sm"
      initialFocus={known ? joinRef : nameRef}
      className="auth-dialog"
      describedBy="auth-dialog-text"
      footer={(
        <>
          {cloud && onLoginWithAccount && (
            <button type="button" className="btn auth-dialog-account" onClick={onLoginWithAccount} disabled={isLoading}>
              {t('collab.authLoginInstead')}
            </button>
          )}
          {!known && (
            <button type="button" className="btn" onClick={() => void handleGuest()} disabled={isLoading}>
              {t('collab.authContinueAsGuest')}
            </button>
          )}
          <button ref={joinRef} type="button" className="btn btn-primary" onClick={() => void handleJoin()} disabled={isLoading}>
            {isLoading ? t('collab.authJoining') : creating ? t('collab.authCreateAction') : t('collab.authJoinAction')}
          </button>
        </>
      )}
    >
      <div
        className="auth-dialog-form"
        onKeyDown={event => {
          if (event.key !== 'Enter' || isLoading) return;
          event.preventDefault();
          void handleJoin();
        }}
      >
        <div id="auth-dialog-text" className="auth-dialog-text">
          {known ? <p>{t('collab.authKnownThere', { name: known.user.name })}</p> : <p>{t('collab.authNameDescription')}</p>}
          {room && <p>{t(known ? 'collab.authRoomHostAgain' : 'collab.authRoomHost', { host: hostName(room.target) })}</p>}
        </div>
        {!known && (
          <label className="auth-dialog-field">
            {t('collab.authDisplayNameLabel')}
            <input
              ref={nameRef}
              type="text"
              className="text-input"
              placeholder={t('collab.authNamePlaceholder')}
              value={name}
              onChange={e => setName(e.target.value)}
              disabled={isLoading}
            />
          </label>
        )}
        {error && <div className="auth-dialog-error" role="alert">{error}</div>}
      </div>
    </Dialog>
  );
};

export default AuthDialog;
