// The start of a result of a cloud run: the first rows or lines of a text of any
// size, and a whole small picture where no bytes travel (the editor in a chat).
// The website checks the rights and the content, as for the whole file
// (readCloudOutput.ts). Loaded on first use.
import { call, WebsiteApiError } from '../../api/website';

/** What the website gives at most of one file, and the largest picture it sends as text. */
export const CLOUD_START_MAX_BYTES = 1024 * 1024;

export type CloudStart =
  | { kind: 'text'; text: string; cut: boolean; size: number }
  | { kind: 'image'; type: string; base64: string; size: number }
  | { kind: 'none'; reason: 'binary' | 'too_large' | 'empty'; size: number };

/** Null from a website that is older than this way, and for a file that is gone. */
export async function readCloudStart(runId: string, key: string, bytes: number, signal: AbortSignal): Promise<CloudStart | null> {
  try {
    return await call<CloudStart>(
      `/runs/${encodeURIComponent(runId)}/outputs/start?key=${encodeURIComponent(key)}&bytes=${bytes}`,
      { signal, headers: { 'x-team-id': teamOf(key) } },
    );
  } catch (error) {
    if (error instanceof WebsiteApiError && (error.status === 404 || error.status === 405)) return null;
    throw error;
  }
}

/** Results are stored by team, run and step. */
export const teamOf = (key: string): string => key.split('/')[0];

const PICTURES = new Set(['image/png', 'image/jpeg', 'image/gif', 'image/webp', 'image/svg+xml']);

/** An address for a picture that came as text. In a picture nothing of an SVG runs. */
export function pictureAddress(start: CloudStart & { kind: 'image' }): string | null {
  return PICTURES.has(start.type) ? `data:${start.type};base64,${start.base64}` : null;
}
