import { defineConfig, searchForWorkspaceRoot } from 'vite';
import react from '@vitejs/plugin-react';
import { resolve } from 'path';
import { readFileSync } from 'fs';
import { visualizer } from 'rollup-plugin-visualizer';
import { LICENSES_FILE, packedLicenses } from './scripts/bundled-licenses.mjs';

// The payloads the editor exchanges with the backend and the website are
// generated from the backend into the repository's contract/ folder.
const contractDir = resolve(__dirname, '../contract');

// Bundle-size analysis: run `npm run build:analyze` to emit `dist/stats.html`.
// The visualizer plugin only loads when BIONODULO_ANALYZE=1 so regular builds
// stay lean.
const analyze = process.env.BIONODULO_ANALYZE === '1';

// Use the package version in both the boot screen and the running app.
const appVersion = JSON.parse(
  readFileSync(new URL('./package.json', import.meta.url), 'utf-8'),
).version as string;

export default defineConfig({
  // Colab and notebook-hosted environments can expose the app below a path
  // prefix. Relative asset URLs keep the built SPA loadable in both root and
  // proxied deployments.
  base: './',
  define: {
    __APP_VERSION__: JSON.stringify(appVersion),
  },
  plugins: [
    react(),
    // The HTML boot screen loads before JavaScript, outside Vite's `define`.
    {
      name: 'bionodulo-html-version',
      transformIndexHtml(html: string) {
        return html.replaceAll('%APP_VERSION%', appVersion);
      },
    },
    packedLicenses(__dirname),
    ...(analyze
      ? [
          visualizer({
            filename: 'dist/stats.html',
            template: 'treemap',
            gzipSize: true,
            brotliSize: true,
            open: false,
          }) as never,
        ]
      : []),
  ],
  root: '.',
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    // The licenses of the bundled packages, for the installer and the hosted editor.
    license: { fileName: LICENSES_FILE },
    rollupOptions: {
      output: {
        // Cache large runtime libraries separately from application code. The
        // names are what scripts/check-bundle-size.mjs looks for.
        manualChunks(id) {
          // Normalise Windows backslashes so the checks work on every OS.
          const p = id.replace(/\\/g, '/');
          if (!p.includes('/node_modules/')) return undefined;
          if (p.includes('/node_modules/react/') ||
              p.includes('/node_modules/react-dom/') ||
              p.includes('/node_modules/scheduler/')) return 'react';
          if (p.includes('/node_modules/yjs/') ||
              p.includes('/node_modules/y-protocols/') ||
              p.includes('/node_modules/y-websocket/') ||
              p.includes('/node_modules/lib0/')) return 'yjs';
          // React Flow's stylesheet stays with the canvas styles that override it,
          // so the order of those rules does not change.
          if ((p.includes('/node_modules/@xyflow/') && !p.endsWith('.css')) ||
              p.includes('/node_modules/d3-')) return 'xyflow';
          if (p.includes('/node_modules/fuse.js/')) return 'fuse';
          if (p.includes('/node_modules/i18next/') ||
              p.includes('/node_modules/react-i18next/')) return 'i18n';
          if (p.includes('/node_modules/zod/')) return 'zod';
          if (p.includes('/node_modules/@clerk/')) return 'clerk';
          return undefined;
        },
      },
    },
  },
  resolve: {
    alias: {
      '@': resolve(__dirname, 'src'),
      '@bionodulo/contract': resolve(contractDir, 'index.ts'),
    },
  },
  server: {
    port: 5173,
    // The dev server serves the contract from outside web/.
    fs: { allow: [searchForWorkspaceRoot(process.cwd()), contractDir] },
    proxy: {
      '/api': 'http://127.0.0.1:8765',
      '/ws': {
        target: 'ws://127.0.0.1:8765',
        ws: true,
      },
    },
  },
});
