/**
 * Open a URL in a new in-app window (Tauri desktop) or a new browser tab (web).
 * On desktop the window inherits the same security allow-list as the main
 * window; on the web it is a window.open call without an opener, so a report
 * cannot send the editor's tab to another address.
 */
export function openInWindow(url: string, title: string): void {
  const tauri = (window as unknown as Record<string, unknown>).__TAURI__;
  if (tauri) {
    // Tauri exposes invoke globally with withGlobalTauri:true
    const invoke = (tauri as { core?: { invoke?: Function } }).core?.invoke;
    if (invoke) {
      invoke('open_in_window', { url, title }).catch(() => window.open(url, '_blank', 'noopener'));
      return;
    }
  }
  window.open(url, '_blank', 'noopener');
}
