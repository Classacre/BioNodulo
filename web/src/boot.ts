// What the editor asks the host for before its application code has arrived:
// the node catalogue and the runtime configuration. Both requests then run
// while the browser downloads the App chunk, and the hooks that need the
// answers (useObjectInfo, useCloudConfig) take the requests over. The hosted
// editor's build carries its configuration and asks for none, except as an MCP
// app, where /api/config goes to the host.

import { apiGet } from './api/client';
import { prefetchObjectInfo } from './api/objectInfoPrefetch';
import { isHostedEditorBuild } from './hostedBuild';
import { getMcpRuntime } from './mcp/runtime';
import type { CloudConfig } from './state/appAtoms';

let configRequest: Promise<CloudConfig | null> | null = null;

/**
 * The configuration a hosted editor's build carries. Null for a desktop or
 * self-hosted build, which asks its backend; for a hosted build made without
 * the Clerk key, which asks the website for it (without Clerk the hosted
 * editor's session would lapse a minute after the page loads); and for the
 * same build served as an MCP app, whose host verified the account and answers
 * /api/config itself, and which never starts Clerk.
 */
export function buildTimeCloudConfig(): CloudConfig | null {
  const clerkPublishableKey = (import.meta.env.VITE_CLERK_PUBLISHABLE_KEY ?? '').trim();
  if (!isHostedEditorBuild() || !clerkPublishableKey || getMcpRuntime()) return null;
  return { editorMode: true, user: null, team: null, accountUrl: null, clerkPublishableKey, oauth: null };
}

function requestCloudConfig(): Promise<CloudConfig | null> {
  const built = buildTimeCloudConfig();
  return built ? Promise.resolve(built) : apiGet<CloudConfig>('/api/config', { anonymous: true });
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
