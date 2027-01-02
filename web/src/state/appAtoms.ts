import { atom } from 'jotai';
import type { AssistantService, ComputeRates, MeTeam } from '@bionodulo/contract';
import type { AuthUser } from '../auth/authStorage';
import { OFFLINE_RATES, storedComputeSpec, type ComputeSpec } from '../utils/computeSpec';

export const authReadyAtom = atom(false);
export const authUserAtom = atom<AuthUser | null>(null);
export const requestedWorkflowIdAtom = atom<string | null>(null);
export const showAuthDialogAtom = atom(false);

/**
 * The editor's runtime configuration: from the build in the hosted editor
 * (boot.ts), from the MCP host inside one, else from the backend's /api/config.
 * Keys it does not know (an older backend sends some) are ignored.
 */
export interface CloudConfig {
  /** Shared stateless editor backend: persist workflows to the website DB and
   *  submit runs to the cloud Batch runner (no in-session execution). */
  editorMode: boolean;
  /**
   * The signed-in cloud account and its team, as the website's /api/me (or
   * the MCP host) reports them; null until read, and in a desktop app, which
   * asks the website when it needs them.
   */
  user: { id: string; name: string; email: string; clerkUserId?: string } | null;
  team: MeTeam | null;
  accountUrl: string | null;
  clerkPublishableKey: string | null;
  /** Clerk OAuth application (public client) for desktop Authorization Code +
   *  PKCE sign-in. Null when the local instance isn't configured for it. */
  oauth: { clientId: string; authorizeUrl: string; tokenUrl: string } | null;
  /**
   * The page reached this host through its collaboration tunnel: a guest of
   * someone else's host, who is served the guest surface only. Absent from a
   * host too old to say.
   */
  tunnelGuest?: boolean;
}

/** null = not yet fetched. Populated once on boot by useCloudConfig. */
export const cloudConfigAtom = atom<CloudConfig | null>(null);

/**
 * Whether there is a website to ask for this person: the hosted editor (and an
 * MCP host) always has one; the desktop app once the configuration has named
 * it and a cloud account is signed in. A guest is nobody to the website.
 */
export const cloudAccountReadyAtom = atom(get => {
  const config = get(cloudConfigAtom);
  return Boolean(config && (config.editorMode || (config.accountUrl && get(authUserAtom)?.kind === 'account')));
});

/** The signed-in team's plan and credit balance from the website's billing API. */
export interface CloudAccount {
  plan: string | null;
  credits: { remaining: number; total: number };
  /** Who answers the hosted assistant for this team; absent from a website too old to say. */
  assistant?: AssistantService | null;
}

/**
 * The live cloud account. Written only by App's visibility-aware credits
 * poller; null while signed out or before the first answer. `/api/config`
 * cannot supply this: the hosted editor and the desktop app have no plan there.
 */
export const cloudAccountAtom = atom<CloudAccount | null>(null);

/** Whether the poller's last request for the credits failed. */
export const cloudCreditsFailedAtom = atom(false);

/** Raised to ask the website for the account and its credits at once: by Try again, and by the assistant when private AI refused. */
export const cloudAskAgainAtom = atom(0);

// Selected cloud compute spec for the next run (set in the Compute panel).
// Persisted to localStorage so it survives reloads. Defaults to a small custom
// size (2 vCPU / 16 GB) within the Free-plan cap; the Compute panel clamps to
// the plan's limits.
const COMPUTE_SPEC_KEY = 'bionodulo.cloud.computeSpec';

function loadComputeSpec(): ComputeSpec {
  try {
    const stored = storedComputeSpec(JSON.parse(localStorage.getItem(COMPUTE_SPEC_KEY) ?? 'null'));
    if (stored) return stored;
  } catch { /* ignore */ }
  return { kind: 'custom', vcpu: 2, ramGb: 16 };
}

const baseComputeSpecAtom = atom<ComputeSpec>(loadComputeSpec());

/** Selected compute spec; writing it also persists to localStorage. */
export const computeSpecAtom = atom(
  (get) => get(baseComputeSpecAtom),
  (_get, set, next: ComputeSpec) => {
    set(baseComputeSpecAtom, next);
    try { localStorage.setItem(COMPUTE_SPEC_KEY, JSON.stringify(next)); } catch { /* ignore */ }
  },
);

/** The website's prices and GPU limits, once the Compute panel has asked for them (features/cloudRuns/computeRates.ts). */
export const computeRatesAtom = atom<ComputeRates>(OFFLINE_RATES);

// Workflow auto-sizing: while true, the Compute panel keeps the spec matched to
// the active workflow (threads demand + GPU need). Any manual slider edit turns
// it off; the panel offers a one-click re-enable. Defaults to on.
const COMPUTE_AUTO_KEY = 'bionodulo.cloud.computeAuto';

function loadComputeAuto(): boolean {
  try {
    const raw = localStorage.getItem(COMPUTE_AUTO_KEY);
    if (raw === 'false') return false;
  } catch { /* ignore */ }
  return true;
}

const baseComputeAutoAtom = atom<boolean>(loadComputeAuto());

/** Whether compute auto-sizing is active; persisted alongside the spec. */
export const computeAutoAtom = atom(
  (get) => get(baseComputeAutoAtom),
  (_get, set, next: boolean) => {
    set(baseComputeAutoAtom, next);
    try { localStorage.setItem(COMPUTE_AUTO_KEY, JSON.stringify(next)); } catch { /* ignore */ }
  },
);
