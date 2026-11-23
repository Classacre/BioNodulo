// The signed-in team's plan and remaining credits, shown in the Cloud badge and
// read by the Compute panel for its caps. Polled in the hosted editor
// (same-origin cookie) and in a local app signed in to a cloud account
// (cross-origin bearer).

import { useEffect } from 'react';
import { useSetAtom } from 'jotai';
import { getCloudCredits } from '../../api/website';
import { cloudAccountAtom } from '../../state/appAtoms';
import {
  CLOUD_CREDITS_POLL_HIDDEN_MS,
  CLOUD_CREDITS_POLL_VISIBLE_MS,
  startVisibilityAwarePolling,
} from '../../utils/pollingPolicy';

export function useCloudCredits({ eligible, teamId }: {
  /** There is a cloud account to ask. */
  eligible: boolean;
  /** The open team; another team starts over. */
  teamId: string | null;
}): void {
  const setCloudAccount = useSetAtom(cloudAccountAtom);
  useEffect(() => {
    if (!eligible) return;
    let cancelled = false;
    const refresh = async () => {
      const credits = await getCloudCredits();
      if (!cancelled && credits) {
        setCloudAccount({
          plan: credits.plan || null,
          credits: { remaining: credits.remaining, total: credits.monthlyCredits },
        });
      }
    };
    const stopPolling = startVisibilityAwarePolling(refresh, CLOUD_CREDITS_POLL_VISIBLE_MS, CLOUD_CREDITS_POLL_HIDDEN_MS);
    return () => {
      cancelled = true;
      stopPolling();
      // Another team or a sign-out must not keep showing this team's plan.
      setCloudAccount(null);
    };
  }, [eligible, teamId, setCloudAccount]);
}
