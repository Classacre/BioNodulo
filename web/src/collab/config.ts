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

/**
 * What this editor means by a room's content: which maps hold what, who may
 * seed a room, what its stamp says. The number rises whenever an editor would
 * damage the room of the editors before it - a page that has not been reloaded
 * writes what it holds into a room it reads differently, and the others take
 * that for the session's work.
 *
 * The website gives a room of its own to each number, so editors of different
 * ones never meet. 1 stands for every editor from before the number existed.
 * The editor never builds a room name itself: it uses the one the website
 * answers with, so against a website from before this number it sits in the
 * room it always did.
 */
export const ROOM_PROTOCOL = 2;
