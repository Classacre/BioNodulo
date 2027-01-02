// Takes the runtime configuration once on boot (the request the start-up
// sent, or the configuration the hosted build carries; see boot.ts) and keeps
// the signed-in account in it. The hosted editor reads the account from the
// website's /api/me; inside an MCP host the configuration already is the
// account the host verified. A desktop or self-hosted app only records the
// configuration; its sign-in is useClerkAuth's and desktopOAuth's.

import { useCallback, useEffect, useRef, useState } from 'react';
import { useAtom, useSetAtom } from 'jotai';
import { takeCloudConfigRequest } from '../../boot';
import { getUserColor } from '../../auth/userColor';
import { setAuthUser } from '../../auth/authStorage';
import { getCurrentUser } from '../../api/website';
import { getMcpRuntime } from '../../mcp/runtime';
import { configureWebsiteApi } from '../../api/session';
import { authUserAtom, cloudConfigAtom, type CloudConfig } from '../../state/appAtoms';
import { setSettingsEditorMode } from '../../settings/store';
import { isTunnelGuest } from '../../auth/identity';
import { initDesktopOAuth } from './desktopOAuth';
import { logError } from '../../state/logging';
import { isHostedEditorBuild } from '../../hostedBuild';
import type { ClerkIdentitySync } from './useClerkAuth';

/** How long the hosted editor waits to learn who is signed in before it goes on without an account. */
export const SIGN_IN_WAIT_MS = 10_000;

export interface UseCloudConfigResult {
  /** The configuration, or null until it is known. */
  cloudConfig: CloudConfig | null;
  /** True when served by the shared stateless editor backend (DB persistence). */
  editorMode: boolean;
  /**
   * Nobody is signed in to the hosted editor, and that is settled: Clerk has
   * loaded without a session, there is no Clerk and the website knows nobody,
   * or no answer came in SIGN_IN_WAIT_MS. False while it is not known. An
   * account can still arrive later.
   */
  signedOut: boolean;
  syncClerkIdentity: (event: ClerkIdentitySync) => Promise<boolean>;
}

/**
 * Without a config the settings keep the mode the page started in: the hosted
 * editor's build keeps them in this browser and never sends them, and so does
 * a page that followed an invitation through a quick tunnel, whose host
 * refuses them. The settings held until the mode was known then go on.
 */
function settleSettingsWithoutConfig(): void {
  setSettingsEditorMode(isHostedEditorBuild() || isTunnelGuest(null));
}

export function useCloudConfig(): UseCloudConfigResult {
  const [cloudConfig, setCloudConfig] = useAtom(cloudConfigAtom);
  const setAuthUserAtom = useSetAtom(authUserAtom);
  const configRef = useRef(cloudConfig);
  configRef.current = cloudConfig;
  const mounted = useRef(true);
  const identityOwner = useRef<object | null>(null);
  const identityRequest = useRef(0);
  const identityAbort = useRef<AbortController | null>(null);
  const [nobody, setNobody] = useState(false);

  const adoptAccount = useCallback((id: string, name: string) => {
    const user = { id, name, color: getUserColor(id), kind: 'account' as const };
    setAuthUser(user);
    setAuthUserAtom(previous => previous?.id === user.id && previous.name === user.name
      && previous.kind === user.kind ? previous : user);
  }, [setAuthUserAtom]);

  const readIdentity = useCallback(async (expected?: ClerkIdentitySync): Promise<boolean> => {
    const config = configRef.current;
    if (!mounted.current || !config?.editorMode) return false;
    const epoch = ++identityRequest.current;
    identityAbort.current?.abort();
    const controller = new AbortController();
    identityAbort.current = controller;
    const current = () => mounted.current && identityRequest.current === epoch
      && (!expected || identityOwner.current === expected.owner)
      && configRef.current?.editorMode === config.editorMode
      && configRef.current?.clerkPublishableKey === config.clerkPublishableKey
      && configRef.current?.accountUrl === config.accountUrl;
    try {
      const u = await getCurrentUser(controller.signal);
      if (!current() || !u?.id || !u.team?.id) return false;
      const clerkUserId = u.clerkUserId || u.id;
      if (expected && (clerkUserId !== expected.userId
        || (expected.orgId && u.team?.clerkOrgId !== expected.orgId))) return false;
      let applied = false;
      setCloudConfig(previous => {
        if (!current() || !previous || previous.editorMode !== config.editorMode
          || previous.clerkPublishableKey !== config.clerkPublishableKey
          || previous.accountUrl !== config.accountUrl) return previous;
        const next = { ...previous,
          user: { id: u.id, clerkUserId, name: u.name || u.email || u.id, email: u.email || '' },
          team: u.team };
        configRef.current = next;
        applied = true;
        return next;
      });
      if (!applied || !current()) return false;
      adoptAccount(clerkUserId, u.name || u.email || u.id);
      return true;
    } catch (err) {
      if (current()) logError('cloud.config.me', err);
      return false;
    } finally {
      if (current()) identityAbort.current = null;
    }
  }, [setCloudConfig, adoptAccount]);

  const syncClerkIdentity = useCallback(async (event: ClerkIdentitySync): Promise<boolean> => {
    const cfg = configRef.current;
    if (!mounted.current || !cfg?.editorMode) return false;
    if (event.ready && !event.userId) setNobody(true);
    if (identityOwner.current !== event.owner) {
      // Clerk's first word names the account that /api/me has already read from the cookie: it is
      // read once more, but nothing that belongs to it starts over meanwhile.
      const confirmed = !identityOwner.current && event.orgId && event.orgId === cfg.team?.clerkOrgId
        && event.userId === cfg.user?.clerkUserId;
      identityOwner.current = event.owner;
      identityRequest.current += 1;
      identityAbort.current?.abort();
      identityAbort.current = null;
      if (confirmed) return event.ready && readIdentity(event);
      if (event.userId) setNobody(false);
      // Even org→null can select a different server fallback team. Private
      // state stays blocked until that owner has a new authoritative /me.
      setCloudConfig(previous => {
        if (!previous) return previous;
        const next = { ...previous, user: null, team: null };
        configRef.current = next;
        return next;
      });
      setAuthUserAtom(null);
    }
    if (!event.ready || !event.userId) return false;
    return readIdentity(event);
  }, [readIdentity, setCloudConfig, setAuthUserAtom]);

  useEffect(() => {
    mounted.current = true;
    let cancelled = false;
    takeCloudConfigRequest()
      .then(cfg => {
        if (cancelled) return;
        if (!cfg) {
          settleSettingsWithoutConfig();
          return;
        }
        configRef.current = cfg;
        setCloudConfig(cfg);
        // Desktop OAuth: if we hold a stored refresh token, restore the session
        // (and keep the access token fresh) without re-opening the browser.
        if (cfg.oauth?.clientId) void initDesktopOAuth(cfg.oauth);
        // Confirm settings persistence mode now that runtime config is known.
        // A guest of someone else's host keeps its settings in this browser
        // too: that host refuses them its own.
        setSettingsEditorMode(Boolean(cfg.editorMode) || isTunnelGuest(cfg));
        // Local/self-host app talking to the cloud account: point website API
        // calls (credits, invites) at the absolute cloud API base + bearer auth.
        // The cloud editor itself is same-origin (editorMode) → keep '/api'.
        if (!cfg.editorMode && cfg.accountUrl) {
          configureWebsiteApi(`${cfg.accountUrl.replace(/\/+$/, '')}/api`);
        }
        // Inside an MCP host the configuration is the account the host
        // verified, the website's /api/me answer (mcp/cloudRuntime.ts selectTeam):
        // the person is that account at once, in the same render as the
        // configuration, and /api/me is not asked again. Elsewhere a cloud
        // editor's configuration carries no account to rely on: it is read
        // from the website, which knows the session. Without it collaboration
        // can't start.
        if (cfg.editorMode && getMcpRuntime() && cfg.user?.id) {
          adoptAccount(cfg.user.clerkUserId || cfg.user.id, cfg.user.name);
        } else if (cfg.editorMode) {
          // Without Clerk nobody can sign in after this answer.
          void readIdentity().then(known => { if (!known && !cfg.clerkPublishableKey) setNobody(true); });
        }
      })
      .catch(err => {
        // /api/config is optional in older backends — degrade to local mode.
        logError('cloud.config.fetch', err);
        settleSettingsWithoutConfig();
        if (!cancelled) {
          setCloudConfig({
            editorMode: false,
            user: null,
            team: null,
            accountUrl: null,
            clerkPublishableKey: null,
            oauth: null,
          });
        }
      });
    return () => {
      cancelled = true;
      mounted.current = false;
      identityRequest.current += 1;
      identityAbort.current?.abort();
    };
    // Run once on mount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Clerk may be blocked or the website out of reach: what needs no account does not wait for them for ever.
  const unknown = Boolean(cloudConfig?.editorMode && !cloudConfig.user && !nobody);
  useEffect(() => {
    if (!unknown) return;
    const timer = setTimeout(() => setNobody(true), SIGN_IN_WAIT_MS);
    return () => clearTimeout(timer);
  }, [unknown]);

  return {
    cloudConfig,
    editorMode: Boolean(cloudConfig?.editorMode),
    signedOut: nobody && !cloudConfig?.user,
    syncClerkIdentity,
  };
}
