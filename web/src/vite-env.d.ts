/// <reference types="vite/client" />

// Injected by vite.config.ts `define`, sourced from package.json.
declare const __APP_VERSION__: string;

// What a build is told about the deployment it is for. The hosted editor's
// build sets them; a desktop or self-hosted build sets none and asks its
// backend's /api/config and /object_info instead.
interface ImportMetaEnv {
  /** Where the hosted editor's editing API lives, e.g. "/api/editor". */
  readonly VITE_EDITOR_API_BASE?: string;
  /** The Clerk publishable key of the website that hosts the editor. */
  readonly VITE_CLERK_PUBLISHABLE_KEY?: string;
  /** Site path of the node catalogue file a hosted build stages beside its assets. */
  readonly VITE_OBJECT_INFO_URL?: string;
}
