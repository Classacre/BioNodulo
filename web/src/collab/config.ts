import { getMcpRuntime } from '../mcp/runtime';

/**
 * Where a collaboration room lives.
 *
 * 'cloud': the hosted editor. A room is a team's workflow, served over a Yjs
 * WebSocket by the Cloudflare Durable-Objects Worker and opened with a room
 * token the website mints. None of the app's own /api/collab routes exist
 * there.
 *
 * 'local': the app's own backend (/ws/collab and /api/collab/*), shared with
 * guests through a temporary tunnel.
 *
 * Chosen at build time (VITE_COLLAB_PROVIDER=durable-objects). An editor
 * embedded in an MCP host has no collaboration.
 */
export type CollabTransport = 'local' | 'cloud';

export const COLLAB_TRANSPORT: CollabTransport = (
  !getMcpRuntime() && (import.meta.env.VITE_COLLAB_PROVIDER || '').trim() === 'durable-objects'
) ? 'cloud' : 'local';

/** The Worker's host when a room token does not name one. */
export const CLOUD_COLLAB_HOST = (import.meta.env.VITE_COLLAB_HOST || '').trim();
