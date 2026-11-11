import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './i18n';
import './index.css';
import { bootProgress } from './state/bootLoader';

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
const mcpApp = document.documentElement.dataset.mcpApp === 'true'
  || new URLSearchParams(window.location.search).get('mcp_app') === '1';
if (mcpApp) {
  document.documentElement.dataset.mcpApp = 'true';
  void import('./mcp').then(loadWebFonts);
} else {
  void import('./App').then(({ default: App }) => {
    createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>);
    loadWebFonts();
  });
}
