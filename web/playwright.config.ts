import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './e2e',
  // The MCP workbench runs only against the production build it is about:
  // e2e/mcp-workbench.config.ts serves web/dist and a separate asset origin.
  testIgnore: 'mcp-workbench.spec.ts',
  timeout: 30_000,
  fullyParallel: true,
  retries: 0,
  use: {
    baseURL: 'http://localhost:5173',
    headless: true,
    viewport: { width: 1280, height: 800 },
  },
  webServer: {
    command: 'npm run dev',
    port: 5173,
    reuseExistingServer: !process.env.CI,
    timeout: 60_000,
  },
});
