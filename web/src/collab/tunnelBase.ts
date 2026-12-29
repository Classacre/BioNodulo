import { apiPost } from '../api/client';

/**
 * Public address guests reach the host through, decided afresh for each share.
 *
 * `roomPublicUrl` is what POST /api/collab/rooms just answered. When it is
 * empty the host has no live public address, so POST /api/collab/tunnel is
 * asked for one: it answers the live address or starts a new quick tunnel.
 * Nothing remembered from an earlier share is used, because a quick tunnel's
 * address dies with its cloudflared process (sleep, a network change) and an
 * invite built on it would lead nowhere.
 *
 * Returns null when no public address can be had; the link is then local only.
 */
export async function resolveTunnelBase(roomPublicUrl: string | null | undefined): Promise<string | null> {
  if (roomPublicUrl) return roomPublicUrl;
  try {
    const tunnel = await apiPost<{ public_url?: string | null } | undefined>('/api/collab/tunnel', undefined, { collabHost: null });
    return tunnel?.public_url || null;
  } catch {
    return null;
  }
}
