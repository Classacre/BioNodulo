// The editor loads most of its surfaces on first use. A tab opened before a
// deploy asks for hashed files the deploy removed, and a dropped request fails
// the same way. Such a failure cannot be retried in the page: the browser and
// React.lazy keep the rejected import, so only a reload fetches the code again.

const CHUNK_LOAD_MESSAGES = [
  /Failed to fetch dynamically imported module/i,
  /error loading dynamically imported module/i,
  /Importing a module script failed/i,
  /Unable to preload CSS/i,
  /Loading (CSS )?chunk .+ failed/i,
];

/** Whether an error is the browser failing to load a piece of the editor's code. */
export function isChunkLoadError(error: unknown): boolean {
  if (!(error instanceof Error)) return false;
  if (error.name === 'ChunkLoadError') return true;
  return CHUNK_LOAD_MESSAGES.some(pattern => pattern.test(error.message));
}

export const CHUNK_RELOAD_FLAG = 'bionodulo.chunkReload';

export interface PreloadErrorReload {
  /** The app is on screen: from now on a failed load is left to the surface that asked for it. */
  started: () => void;
  /** A reload is on its way; the failure it answers need not be reported. */
  reloading: () => boolean;
  dispose: () => void;
}

/**
 * Answer a failed code load while the app is still starting by reloading the
 * page once. There is nothing to lose yet, and the reload fetches the files of
 * the current deploy. A flag in sessionStorage stops a loop when the reload
 * does not help; it is cleared once the app has started, so a later start in
 * the same tab gets its one reload too. Once the app is on screen nothing
 * reloads by itself: the person may have unsaved work, and the surface that
 * failed offers Reload itself.
 */
export function installPreloadErrorReload(
  target: Window = window,
  reload: () => void = () => target.location.reload(),
): PreloadErrorReload {
  let started = false;
  let reloading = false;
  const onPreloadError = (event: Event) => {
    if (started || reloading) return;
    try {
      if (target.sessionStorage.getItem(CHUNK_RELOAD_FLAG)) return;
      target.sessionStorage.setItem(CHUNK_RELOAD_FLAG, '1');
    } catch {
      // Without storage a loop could not be stopped: leave it to the boot error.
      return;
    }
    reloading = true;
    event.preventDefault();
    reload();
  };
  target.addEventListener('vite:preloadError', onPreloadError);
  return {
    started: () => {
      // A module whose load was answered with a reload resolves empty; that is no start.
      if (reloading) return;
      started = true;
      try { target.sessionStorage.removeItem(CHUNK_RELOAD_FLAG); } catch { /* storage blocked */ }
    },
    reloading: () => reloading,
    dispose: () => target.removeEventListener('vite:preloadError', onPreloadError),
  };
}
