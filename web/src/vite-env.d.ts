/// <reference types="vite/client" />

// Injected by vite.config.ts `define`, sourced from package.json.
declare const __APP_VERSION__: string;

interface ImportMetaEnv {
  /** Site path of the node catalogue file a hosted build stages beside its assets. */
  readonly VITE_OBJECT_INFO_URL?: string;
}
