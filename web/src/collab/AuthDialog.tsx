import React, { useState, useCallback, useRef } from 'react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import { setAuthSession } from '../auth/authStorage';
import { fetchToken, generateGuestName, isAuthTokenError } from '../auth/guestAuth';
import { logError } from '../state/logging';
import Dialog from '../components/ui/Dialog';
import '../i18n/locales/en-surfaces/collab';

interface AuthDialogProps {
  isOpen: boolean;
  onLogin: (name: string) => void;
  onClose: () => void;
  /**
   * Cloud mode: the name field alone is enough (no local auth backend), and a
   * "Log in" action may be offered — signing in keeps the user in the same
   * workflow (in-page Clerk modal), so joining resumes automatically.
   */
  cloud?: boolean;
  onLoginWithAccount?: () => void;
}

function authTokenErrorMessage(err: unknown, fallbackKey: string, t: TFunction): string {
  if (isAuthTokenError(err)) {
    if (err.code === 'missing_token') {
      return t('collab.authResponseMissingToken');
    }
    return t('collab.authFailedWithStatus', { status: err.status, body: err.body });
  }
  return err instanceof Error ? err.message : t(fallbackKey);
}

// Mounted only while open, so every opening starts with an empty form.
const AuthDialog: React.FC<AuthDialogProps> = ({ isOpen, ...props }) => (isOpen ? <OpenAuthDialog {...props} /> : null);

// Drawn by the shared dialog shell, so it takes its place on the dialog stack:
// opened from the Share dialog it sits above it, owns Escape and focus until
// it closes, and gives focus back to what opened it.
const OpenAuthDialog: React.FC<Omit<AuthDialogProps, 'isOpen'>> = ({ onLogin, onClose, cloud = false, onLoginWithAccount }) => {
  const { t } = useTranslation();
  const [name, setName] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const nameRef = useRef<HTMLInputElement>(null);

  const signIn = useCallback(async (displayName: string, scope: 'join' | 'guest') => {
    setIsLoading(true);
    setError(null);
    try {
      // The hosted editor has no sign-in of its own: the name is the identity
      // and the caller completes the invitation with it.
      if (!cloud) setAuthSession(await fetchToken(displayName));
      onLogin(displayName);
    } catch (err) {
      logError(`collab.auth.${scope}`, err);
      setError(authTokenErrorMessage(err, scope === 'join' ? 'collab.authJoinError' : 'collab.authGuestJoinError', t));
    } finally {
      setIsLoading(false);
    }
  }, [cloud, onLogin, t]);
  const handleJoin = () => signIn(name.trim() || generateGuestName(), 'join');
  const handleGuest = () => signIn(generateGuestName(), 'guest');

  return (
    <Dialog
      title={t('collab.authJoinTitle')}
      onClose={onClose}
      width={380}
      hideTitle
      initialFocus={nameRef}
      className="auth-dialog"
      style={{ maxWidth: '90vw' }}
    >
      <div
        className="auth-dialog-form"
        onKeyDown={event => {
          if (event.key !== 'Enter' || isLoading) return;
          event.preventDefault();
          void handleJoin();
        }}
      >
        <h2 className="auth-dialog-title">{t('collab.authJoinTitle')}</h2>
        <p className="auth-dialog-text">{t('collab.authJoinDescription')}</p>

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

        {error && <div className="auth-dialog-error" role="alert">{error}</div>}

        <div className="auth-dialog-actions">
          <button type="button" className="btn btn-primary" onClick={() => void handleJoin()} disabled={isLoading}>
            {isLoading ? t('collab.authJoining') : t('collab.authJoinAction')}
          </button>
          <button type="button" className="btn" onClick={() => void handleGuest()} disabled={isLoading}>
            {t('collab.authContinueAsGuest')}
          </button>
          {cloud && onLoginWithAccount && (
            <button type="button" className="btn auth-dialog-account" onClick={onLoginWithAccount} disabled={isLoading}>
              {t('collab.authLoginInstead')}
            </button>
          )}
        </div>

        <div className="auth-dialog-hint">{t('collab.authSecureTokenHint')}</div>
      </div>
    </Dialog>
  );
};

export default AuthDialog;
