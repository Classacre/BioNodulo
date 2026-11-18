import React, { useState, useCallback, useId, useLayoutEffect, useRef } from 'react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import { fetchToken, setAuthSession, generateGuestName, isAuthTokenError } from './auth';
import { logError } from '../state/logging';
import { useDialogStackPlace } from '../components/ui/Dialog';
import { useFocusTrap } from '../hooks/ui';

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

const OpenAuthDialog: React.FC<Omit<AuthDialogProps, 'isOpen'>> = ({ onLogin, onClose, cloud = false, onLoginWithAccount }) => {
  const { t } = useTranslation();
  const [name, setName] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const nameRef = useRef<HTMLInputElement>(null);
  const titleId = useId();

  // It opens from a dialog (sharing a link while signed out) as well as from
  // the page, so it takes its place on the dialog stack: drawn above the
  // dialog that opened it and owning Escape and focus until it closes.
  const { zIndex } = useDialogStackPlace();
  useFocusTrap(dialogRef, true, onClose);
  // After the trap, so the trap records the opener to give focus back to.
  useLayoutEffect(() => {
    nameRef.current?.focus();
  }, []);

  const handleJoin = useCallback(async () => {
    const displayName = name.trim() || generateGuestName();
    setIsLoading(true);
    setError(null);
    try {
      if (cloud) {
        // Cloud editor: no local auth backend — the name is the identity and
        // the caller (App) completes the invite redemption with it.
        onLogin(displayName);
      } else {
        const session = await fetchToken(displayName);
        setAuthSession(session);
        onLogin(displayName);
      }
    } catch (err) {
      logError('collab.auth.join', err);
      setError(authTokenErrorMessage(err, 'collab.authJoinError', t));
    } finally {
      setIsLoading(false);
    }
  }, [name, onLogin, t, cloud]);

  const handleGuest = useCallback(async () => {
    const guestName = generateGuestName();
    setIsLoading(true);
    setError(null);
    try {
      if (cloud) {
        onLogin(guestName);
        return;
      }
      const session = await fetchToken(guestName);
      setAuthSession(session);
      onLogin(guestName);
    } catch (err) {
      logError('collab.auth.guest', err);
      setError(authTokenErrorMessage(err, 'collab.authGuestJoinError', t));
    } finally {
      setIsLoading(false);
    }
  }, [onLogin, t]);

  const handleKeyDown = useCallback((e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !isLoading) {
      e.preventDefault();
      handleJoin();
    }
  }, [handleJoin, isLoading]);

  return (
    <div
      className="auth-dialog-overlay"
      style={{
        position: 'fixed',
        inset: 0,
        background: 'rgba(0, 0, 0, 0.5)',
        backdropFilter: 'blur(4px)',
        WebkitBackdropFilter: 'blur(4px)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        zIndex,
      }}
      onClick={onClose}
    >
      <div
        ref={dialogRef}
        className="auth-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        style={{
          background: 'var(--surface)',
          border: '1px solid var(--border)',
          borderRadius: 12,
          width: 380,
          maxWidth: '90vw',
          padding: '28px 24px',
          boxShadow: '0 12px 40px rgba(0,0,0,0.3)',
        }}
        onClick={e => e.stopPropagation()}
        onKeyDown={handleKeyDown}
      >
        <h2 id={titleId} style={{
          margin: '0 0 6px',
          fontSize: 18,
          fontWeight: 700,
          color: 'var(--text)',
        }}>
          {t('collab.authJoinTitle')}
        </h2>
        <p style={{
          margin: '0 0 20px',
          fontSize: 13,
          color: 'var(--muted)',
          lineHeight: 1.5,
        }}>
          {t('collab.authJoinDescription')}
        </p>

        <div style={{ marginBottom: 16 }}>
          <label style={{
            display: 'block',
            fontSize: 12,
            fontWeight: 600,
            color: 'var(--text)',
            marginBottom: 6,
          }}>
            {t('collab.authDisplayNameLabel')}
          </label>
          <input
            ref={nameRef}
            type="text"
            placeholder={t('collab.authNamePlaceholder')}
            value={name}
            onChange={e => setName(e.target.value)}
            disabled={isLoading}
            style={{
              width: '100%',
              padding: '10px 12px',
              borderRadius: 8,
              border: '1px solid var(--border)',
              background: 'var(--surface-2)',
              color: 'var(--text)',
              fontSize: 14,
              outline: 'none',
              boxSizing: 'border-box',
              transition: 'border-color 0.2s',
            }}
            onFocus={e => {
              e.currentTarget.style.borderColor = 'var(--accent)';
            }}
            onBlur={e => {
              e.currentTarget.style.borderColor = 'var(--border)';
            }}
          />
        </div>

        {error && (
          <div style={{
            marginBottom: 16,
            padding: '8px 12px',
            borderRadius: 6,
            background: 'rgba(239, 68, 68, 0.1)',
            border: '1px solid rgba(239, 68, 68, 0.2)',
            color: '#ef4444',
            fontSize: 12,
          }}>
            {error}
          </div>
        )}

        <div style={{
          display: 'flex',
          flexDirection: 'column',
          gap: 8,
        }}>
          <button
            className="btn btn-primary"
            onClick={handleJoin}
            disabled={isLoading}
            style={{
              width: '100%',
              padding: '10px 16px',
              borderRadius: 8,
              border: 'none',
              background: isLoading ? 'var(--border)' : 'var(--accent)',
              color: '#fff',
              fontSize: 14,
              fontWeight: 600,
              cursor: isLoading ? 'not-allowed' : 'pointer',
              opacity: isLoading ? 0.7 : 1,
              transition: 'opacity 0.2s',
            }}
          >
            {isLoading ? t('collab.authJoining') : t('collab.authJoinAction')}
          </button>

          <button
            className="btn"
            onClick={handleGuest}
            disabled={isLoading}
            style={{
              width: '100%',
              padding: '10px 16px',
              borderRadius: 8,
              border: '1px solid var(--border)',
              background: 'transparent',
              color: 'var(--muted)',
              fontSize: 13,
              cursor: isLoading ? 'not-allowed' : 'pointer',
              opacity: isLoading ? 0.5 : 1,
            }}
          >
            {t('collab.authContinueAsGuest')}
          </button>

          {cloud && onLoginWithAccount && (
            <button
              className="btn"
              onClick={onLoginWithAccount}
              disabled={isLoading}
              style={{
                width: '100%',
                padding: '10px 16px',
                borderRadius: 8,
                border: '1px solid var(--accent, #2dd4bf)',
                background: 'transparent',
                color: 'var(--accent, #2dd4bf)',
                fontSize: 13,
                fontWeight: 600,
                cursor: isLoading ? 'not-allowed' : 'pointer',
                opacity: isLoading ? 0.5 : 1,
                marginTop: 8,
              }}
            >
              {t('collab.authLoginInstead')}
            </button>
          )}
        </div>

        <div style={{
          marginTop: 16,
          textAlign: 'center',
          fontSize: 11,
          color: 'var(--muted)',
        }}>
          {t('collab.authSecureTokenHint')}
        </div>
      </div>
    </div>
  );
};

export default AuthDialog;
