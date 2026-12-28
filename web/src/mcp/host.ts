import { App } from '@modelcontextprotocol/ext-apps';
import { decodeToolResult, record, safeHttpsUrl, type OpenContext, type RecordValue, type WorkbenchHost } from './hostUtils';
import { createHeightRequest } from './hostSize';

export function createWorkbenchHost(): WorkbenchHost {
  const app = new App(
    { name: 'BioNodulo', version: __APP_VERSION__ },
    {},
    { autoResize: false },
  );
  const listeners = new Set<(context: OpenContext) => void>();
  let latest: OpenContext | undefined;
  let connection: Promise<void> | undefined;
  const theme = (value?: string) => {
    if (value) document.documentElement.classList.toggle('dark', value === 'dark');
  };
  const requestHeight = createHeightRequest(app);
  // Register before connect: a host can deliver the opening result immediately.
  app.ontoolresult = (result) => {
    if (result.isError) return;
    const data = record(result.structuredContent);
    if (!('capabilities' in data || 'workflow_id' in data || 'team_id' in data || 'run_id' in data))
      return;
    latest = data as OpenContext;
    for (const listener of listeners) listener(latest);
  };
  app.onhostcontextchanged = (context) => {
    theme(context.theme);
    requestHeight();
  };
  return {
    connect() {
      connection ??= app.connect(undefined, { timeout: 20_000 }).then(() => {
        theme(app.getHostContext()?.theme);
        requestHeight();
      });
      return connection;
    },
    async tool<T>(name: string, args: RecordValue = {}) {
      return decodeToolResult<T>(await app.callServerTool({ name, arguments: args }));
    },
    onOpen(listener) {
      listeners.add(listener);
      if (latest) listener(latest);
      return () => {
        listeners.delete(listener);
      };
    },
    async message(text) {
      const result = await app.sendMessage({ role: 'user', content: [{ type: 'text', text }] });
      if (result.isError) throw new Error('The host could not send your message.');
    },
    async context(value) {
      await app.updateModelContext({ structuredContent: value });
    },
    async openLink(url) {
      const result = await app.openLink({ url: safeHttpsUrl(url) });
      if (result.isError) throw new Error('The host could not open this link.');
    },
    canFullscreen: () =>
      app.getHostContext()?.availableDisplayModes?.includes('fullscreen') ?? false,
    async fullscreen() {
      await app.requestDisplayMode({ mode: 'fullscreen' });
    },
  };
}
