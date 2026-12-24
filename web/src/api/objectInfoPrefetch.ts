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
import { safeValidateObjectInfo } from './validators';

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

/**
 * How long the catalogue file may stay silent before the API is asked. The file
 * is large, so its whole time is not limited: a slow line that keeps delivering
 * gets there.
 */
export const STATIC_SILENCE_MS = 10_000;

/** The catalogue in the file; throws when it goes silent or holds no nodes. */
async function readCatalogueFile(url: string, signal: AbortSignal): Promise<unknown> {
  const reading = new AbortController();
  const stop = () => reading.abort(signal.reason);
  let silence: ReturnType<typeof setTimeout> | undefined;
  const heard = () => {
    clearTimeout(silence);
    silence = setTimeout(
      () => reading.abort(new Error(`Nothing arrived for ${STATIC_SILENCE_MS / 1000} s (${url})`)), STATIC_SILENCE_MS);
  };
  signal.addEventListener('abort', stop, { once: true });
  try {
    heard();
    // Public, same-origin and immutable: no cookie or token goes with it.
    const response = await fetch(url, { credentials: 'omit', signal: reading.signal });
    if (!response.ok || !response.body) throw new Error(`HTTP ${response.status} ${response.statusText} (${url})`);
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let text = '';
    for (;;) {
      heard();
      const { done, value } = await reader.read();
      if (done) break;
      text += decoder.decode(value, { stream: true });
    }
    const catalogue = safeValidateObjectInfo(JSON.parse(text + decoder.decode()));
    if (!catalogue.ok) throw catalogue.error;
    if (Object.keys(catalogue.value).length === 0) throw new Error(`No nodes in the catalogue file (${url})`);
    return catalogue.value;
  } finally {
    clearTimeout(silence);
    signal.removeEventListener('abort', stop);
  }
}

async function readStaticObjectInfo(url: string, signal: AbortSignal): Promise<unknown> {
  try {
    return await readCatalogueFile(url, signal);
  } catch (err) {
    if (signal.aborted) throw err;
    // A missing, silent or damaged file costs one request to the API, not the editor.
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
