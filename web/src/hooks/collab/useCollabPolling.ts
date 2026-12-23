// Who the app's own backend says is in a room, with the role it gave each
// participant (30 s while the window is visible, 120 s hidden). Local
// transport only: the cloud transport has no such route, and its people list
// comes from the room's own presence.

import { useEffect, useCallback } from 'react';
import { apiGet } from '../../api/client';
import { collabToken } from '../../api/remoteBase';
import { logError } from '../../state/logging';
import type { LivePresenceUser } from '../../collab/types';
import {
  COLLAB_PRESENCE_POLL_HIDDEN_MS,
  COLLAB_PRESENCE_POLL_VISIBLE_MS,
  isBrowserDocumentHidden,
  startVisibilityAwarePolling,
} from '../../utils/pollingPolicy';

export interface UseCollabPollingArgs {
  collabEnabled: boolean;
  setLivePresenceUsers: (users: LivePresenceUser[]) => void;
}

export function useCollabPolling({
  collabEnabled,
  setLivePresenceUsers,
}: UseCollabPollingArgs): void {
  const fetchLivePresence = useCallback(async () => {
    if (!collabEnabled) return;
    if (isBrowserDocumentHidden()) return;
    const token = collabToken();
    if (!token) return;
    try {
      const data = await apiGet<{ users?: LivePresenceUser[] }>('/api/collab/presence');
      setLivePresenceUsers(data.users ?? []);
    } catch (err) {
      logError('collab.presence.fetch', err);
      // Room-local awareness still drives collaborative cursor rendering.
    }
  }, [collabEnabled, setLivePresenceUsers]);

  useEffect(() => {
    if (!collabEnabled) return;
    const tick = async () => {
      await fetchLivePresence();
    };
    return startVisibilityAwarePolling(
      tick,
      COLLAB_PRESENCE_POLL_VISIBLE_MS,
      COLLAB_PRESENCE_POLL_HIDDEN_MS,
    );
  }, [collabEnabled, fetchLivePresence]);
}
