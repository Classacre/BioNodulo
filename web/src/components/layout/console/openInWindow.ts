import { isDesktop, openInWindow as openInAppWindow } from '../../../desktop/host';

/**
 * Open a page of the backend in a window of its own (desktop) or a new browser
 * tab (web). The desktop window can call nothing in the app. Where the shell
 * refuses (an address that is not the backend's, or a page it does not
 * answer), a new tab is the fallback: the shell sends it to the system browser.
 * A tab gets no opener, so a report cannot send the editor's tab elsewhere.
 */
export function openInWindow(url: string, title: string): void {
  if (!isDesktop()) {
    window.open(url, '_blank', 'noopener');
    return;
  }
  openInAppWindow(url, title).catch(() => window.open(url, '_blank', 'noopener'));
}
