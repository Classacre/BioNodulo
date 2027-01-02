// The signed-in team's plan, remaining credits and assistant, shown in the Cloud
// badge and the assistant, and read by the Compute panel for its caps. Polled in the hosted editor
// (same-origin cookie) and in a local app signed in to a cloud account
// (cross-origin bearer).

import { useEffect } from 'react';
import { useStore } from 'jotai';
import { getCloudCredits } from '../../api/website';
import { cloudAccountAtom, cloudAskAgainAtom, cloudCreditsFailedAtom } from '../../state/appAtoms';
import {
  CLOUD_CREDITS_POLL_HIDDEN_MS,
  CLOUD_CREDITS_POLL_VISIBLE_MS,
  startVisibilityAwarePolling,
} from '../../utils/pollingPolicy';

export function useCloudCredits({ eligible, teamId, accountId = null }: {
  /** There is a cloud account to ask. */
  eligible: boolean;
  /** The open team; another team starts over. */
  teamId: string | null;
  /** The desktop app's account, whose team is not known here; another account starts over. */
  accountId?: string | null;
}): void {
  const store = useStore();
  useEffect(() => {
    if (!eligible) return;
    let cancelled = false;
    const refresh = async () => {
      const credits = await getCloudCredits();
      if (cancelled) return;
      store.set(cloudCreditsFailedAtom, !credits);
      if (credits) {
        store.set(cloudAccountAtom, {
          plan: credits.plan || null,
          credits: { remaining: credits.remaining, total: credits.monthlyCredits },
          assistant: credits.assistant,
        });
      }
    };
    const stopPolling = startVisibilityAwarePolling(refresh, CLOUD_CREDITS_POLL_VISIBLE_MS, CLOUD_CREDITS_POLL_HIDDEN_MS);
    const stopAsking = store.sub(cloudAskAgainAtom, () => { void refresh(); });
    return () => {
      cancelled = true;
      stopPolling();
      stopAsking();
      // Another team or a sign-out must not keep showing this team's plan.
      store.set(cloudAccountAtom, null);
      store.set(cloudCreditsFailedAtom, false);
    };
  }, [eligible, teamId, accountId, store]);
}
