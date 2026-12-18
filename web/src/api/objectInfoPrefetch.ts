// The node catalogue request. The editor needs the catalogue before it can draw
// any node, so the start-up asks for it while the application code is still
// downloading (prefetchObjectInfo, called by boot) and the catalogue hook takes
// that request over instead of sending a second one.
//
// The hosted build ships the catalogue as a content-hashed file beside its
// own assets (VITE_OBJECT_INFO_URL), staged from the commit the build came
// from: a CDN serves it, where the API route would wake the editing backend.
// Local and desktop builds never set it and ask their own backend.

import { apiGet } from './client';
import { getMcpRuntime } from '../mcp/runtime';
import { logError } from '../state/logging';

/** Where the catalogue is read from on the editing API. */
export function objectInfoUrl(): string {
  return '/object_info';
}

/** The static catalogue file of this build, when it has one. */
export function staticObjectInfoUrl(): string | undefined {
  // An MCP-app page runs in the host's sandbox, where this site-relative path
  // names nothing; it reads the catalogue through the host instead.
  if (getMcpRuntime()) return undefined;
  return import.meta.env.VITE_OBJECT_INFO_URL || undefined;
}

export interface ObjectInfoRequest {
  /** The raw catalogue, unvalidated. */
  response: Promise<unknown>;
  abort(): void;
}

async function readStaticObjectInfo(url: string, signal: AbortSignal): Promise<unknown> {
  try {
    // Public, same-origin and immutable: no cookie or token goes with it.
    const response = await fetch(url, { credentials: 'omit', signal });
    if (!response.ok) throw new Error(`HTTP ${response.status} ${response.statusText} (${url})`);
    return await response.json();
  } catch (err) {
    if (signal.aborted) throw err;
    // A missing or damaged file costs one request to the API, not the editor.
    logError('objectInfo.static', err);
    return apiGet<unknown>(objectInfoUrl(), { signal });
  }
}

function requestObjectInfo(): ObjectInfoRequest {
  const controller = new AbortController();
  const staticUrl = staticObjectInfoUrl();
  return {
    response: staticUrl
      ? readStaticObjectInfo(staticUrl, controller.signal)
      : apiGet<unknown>(objectInfoUrl(), { signal: controller.signal }),
    abort: () => controller.abort(),
  };
}

let prefetched: ObjectInfoRequest | null = null;

/** Starts the catalogue request once; later calls keep the one under way. */
export function prefetchObjectInfo(): void {
  if (prefetched) return;
  prefetched = requestObjectInfo();
  // A failure is reported by whoever takes the request over.
  prefetched.response.catch(() => undefined);
}

/**
 * The prefetched request, handed over once, else a new request. Each call
 * after the first therefore reads the catalogue afresh.
 */
export function takeObjectInfoRequest(): ObjectInfoRequest {
  const request = prefetched ?? requestObjectInfo();
  prefetched = null;
  return request;
}
