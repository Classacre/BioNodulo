import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { initialLanguageReady } from './i18n';
// One stylesheet per area of the editor, in cascade order: later files may
// refine rules of earlier ones. Feature styles under styles/ux/ are imported by
// the components that use them.
import './styles/reset.css';
import './styles/tokens.css';
import './styles/controls.css';
import './styles/shell.css';
import './styles/canvas.css';
import './styles/collab.css';
import './styles/console.css';
import './styles/modals.css';
import './styles/panels.css';
import './styles/ui.css';
import './styles/fluorescence.css';
import { boot } from './boot';
import { isMcpApp } from './mcp/hostUtils';
import { bootFailed, bootProgress } from './state/bootLoader';
import ErrorBoundary from './components/layout/ErrorBoundary';
import { loadNodeSearchesWhenIdle } from './features/nodeSearch/searchesOnFirstUse';
import { logError } from './state/logging';
import { installPreloadErrorReload } from './utils/chunkLoad';

// The bundle has parsed and i18n/styles are loaded; advance the boot loader so
// the user sees motion even before the app finishes its first data fetches.
bootProgress(35, 'Loading interface…');

const WEB_FONTS_URL = 'https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&family=JetBrains+Mono:wght@400;500&display=swap';

// The web fonts are requested only once the first render is scheduled, so a
// slow or unreachable font host never holds back first paint. Until they
// arrive (or for good, offline) the system fonts at the end of each
// font-family stack are used.
function loadWebFonts(): void {
  const link = document.createElement('link');
  link.rel = 'stylesheet';
  link.href = WEB_FONTS_URL;
  document.head.appendChild(link);
}

// Resources use an opaque host URL, so accept the server-injected marker too.
const mcpApp = isMcpApp(document, window.location.search);
// A deploy replaces the hashed chunks; while the app starts, one reload
// fetches the current ones (see installPreloadErrorReload).
const preloadErrorReload = installPreloadErrorReload();

// A chunk that fails to load (offline, or a deploy replaced the hashed files)
// would otherwise leave the boot loader spinning forever.
function failBoot(error: unknown): void {
  if (preloadErrorReload.reloading()) return;
  logError('boot.chunk', error);
  bootFailed();
}

// The language the editor starts in is there before anything renders; if its
// strings did not arrive, the editor starts in English (see i18n).
const languageReady = initialLanguageReady.catch(error => logError('boot.locale', error));

if (mcpApp) {
  document.documentElement.dataset.mcpApp = 'true';
  // The MCP entry and the language's strings load at once; it waits for the strings before it renders.
  void Promise.all([import('./mcp'), languageReady]).then(() => {
    preloadErrorReload.started();
    loadWebFonts();
  }).catch(failBoot);
} else {
  // The catalogue and the configuration are requested while the App chunk
  // downloads, not after it has run.
  boot();
  void Promise.all([import('./App'), languageReady]).then(([{ default: App }]) => {
    createRoot(document.getElementById('root')!).render(
      <StrictMode>
        <ErrorBoundary name="app" variant="page"><App /></ErrorBoundary>
      </StrictMode>,
    );
    preloadErrorReload.started();
    loadWebFonts();
    loadNodeSearchesWhenIdle();
  }).catch(failBoot);
}
