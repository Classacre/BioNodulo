// What the editor asks the host for before its application code has arrived:
// the node catalogue and the runtime configuration. Both requests then run
// while the browser downloads the App chunk, and the hooks that need the
// answers (useObjectInfo, useCloudConfig) take the requests over.

import { apiGet } from './api/client';
import { prefetchObjectInfo } from './api/objectInfoPrefetch';
import type { CloudConfig } from './state/appAtoms';

let configRequest: Promise<CloudConfig | null> | null = null;

function requestCloudConfig(): Promise<CloudConfig | null> {
  return apiGet<CloudConfig>('/api/config', { anonymous: true });
}

/** Starts the start-up requests. Only the editor page calls it: an MCP-app page reads both through its host. */
export function boot(): void {
  prefetchObjectInfo();
  if (!configRequest) {
    configRequest = requestCloudConfig();
    // A failure is reported by whoever takes the request over.
    configRequest.catch(() => undefined);
  }
}

/** The /api/config request boot started, handed over once, else a new request. */
export function takeCloudConfigRequest(): Promise<CloudConfig | null> {
  const request = configRequest ?? requestCloudConfig();
  configRequest = null;
  return request;
}
