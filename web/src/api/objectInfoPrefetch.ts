// The node catalogue request. The editor needs the catalogue before it can draw
// any node, so the start-up asks for it while the application code is still
// downloading (prefetchObjectInfo, called by boot) and the catalogue hook takes
// that request over instead of sending a second one.

import { apiGet } from './client';

/** Where the catalogue is read from. */
export function objectInfoUrl(): string {
  return '/object_info';
}

export interface ObjectInfoRequest {
  /** The raw catalogue, unvalidated. */
  response: Promise<unknown>;
  abort(): void;
}

function requestObjectInfo(): ObjectInfoRequest {
  const controller = new AbortController();
  return {
    response: apiGet<unknown>(objectInfoUrl(), { signal: controller.signal }),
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
