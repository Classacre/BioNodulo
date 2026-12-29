// What a build knows about the deployment it is for before any request: the
// start-up (boot.ts) reads it, so it stays a module of its own that takes
// nothing else onto the editor's first script.

/**
 * The hosted editor is built with the address of its API; a desktop or
 * self-hosted build is not. Known before the first request, unlike the
 * editor mode the backend reports.
 */
export function isHostedEditorBuild(): boolean {
  return Boolean(import.meta.env.VITE_EDITOR_API_BASE);
}

/** The address of the hosted editor's API without a slash at its end; empty in any other build. */
export function hostedEditorApiBase(): string {
  return (import.meta.env.VITE_EDITOR_API_BASE || '').replace(/\/+$/, '');
}
