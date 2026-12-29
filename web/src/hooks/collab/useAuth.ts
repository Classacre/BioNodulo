// Encapsulates the auth init flow + login/close handlers that App.tsx used to
// run inline. Returns a small object the host component can spread into
// `<AuthDialog>` and the rest of the auth-aware UI.
//
// Behaviour: if collab is disabled or settings haven't loaded yet, mark auth
// as ready and skip the dialog. A signed-in cloud account is who the person
// is: it is the website's to confirm, so the app's own backend is not asked.
// Otherwise call `initAuth()`, populate the authUser atom on success, and
// prompt for login on failure.

import { useCallback, useEffect } from 'react';
import { useAtom } from 'jotai';
import { cloudAccount, getAuthUser } from '../../auth/authStorage';
import { initAuth } from '../../auth/guestAuth';
import { authReadyAtom, authUserAtom, showAuthDialogAtom } from '../../state/appAtoms';

export interface UseAuthArgs {
  collabEnabled: boolean;
  settingsReady: boolean;
  /**
   * The identity is the signed-in cloud account (the hosted editor and an MCP
   * host; useCloudConfig reads it). When true we mark auth ready and never
   * show the guest AuthDialog.
   */
  accountIdentity?: boolean;
}

export interface UseAuthResult {
  authUser: ReturnType<typeof getAuthUser> | null;
  authReady: boolean;
  showAuthDialog: boolean;
  setShowAuthDialog: (open: boolean) => void;
  handleAuthLogin: (name: string) => void;
  handleAuthClose: () => void;
}

export function useAuth({ collabEnabled, settingsReady, accountIdentity = false }: UseAuthArgs): UseAuthResult {
  const [authUser, setAuthUser] = useAtom(authUserAtom);
  const [authReady, setAuthReady] = useAtom(authReadyAtom);
  const [showAuthDialog, setShowAuthDialog] = useAtom(showAuthDialogAtom);

  useEffect(() => {
    let cancelled = false;
    // The account's identity is set by useCloudConfig: never prompt the guest dialog.
    if (accountIdentity) {
      setAuthReady(true);
      setShowAuthDialog(false);
      return;
    }
    if (!collabEnabled || !settingsReady) {
      setAuthReady(true);
      setShowAuthDialog(false);
      return;
    }
    const account = cloudAccount();
    if (account) {
      // Whether the backend knows this person shows at the create or join,
      // which may have opened the dialog by now: it is left as it is.
      setAuthUser(previous => (previous?.id === account.id ? previous : account));
      setAuthReady(true);
      return;
    }
    setAuthReady(false);
    initAuth().then(valid => {
      if (cancelled) return;
      if (valid) {
        setAuthUser(getAuthUser());
        setShowAuthDialog(false);
      } else {
        setAuthUser(null);
        setShowAuthDialog(true);
      }
    }).finally(() => {
      if (!cancelled) setAuthReady(true);
    });
    return () => { cancelled = true; };
  }, [accountIdentity, collabEnabled, settingsReady, setAuthReady, setAuthUser, setShowAuthDialog]);

  const handleAuthLogin = useCallback((_name: string) => {
    setAuthUser(getAuthUser());
    setAuthReady(true);
    setShowAuthDialog(false);
  }, [setAuthReady, setAuthUser, setShowAuthDialog]);

  const handleAuthClose = useCallback(() => {
    // Closing without logging in keeps the app usable — collab just won't
    // connect. Auth dialog can be reopened from the top-bar avatar.
    setShowAuthDialog(false);
  }, [setShowAuthDialog]);

  return {
    authUser,
    authReady,
    showAuthDialog,
    setShowAuthDialog,
    handleAuthLogin,
    handleAuthClose,
  };
}
