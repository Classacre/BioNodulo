import { describe, expect, it, vi } from 'vitest';

const loading = vi.hoisted(() => ({ entry: false, releaseLanguage: () => {} }));

vi.mock('../../mcp/hostUtils', async importOriginal => ({
  ...await importOriginal<typeof import('../../mcp/hostUtils')>(),
  isMcpApp: () => true,
}));
vi.mock('../../i18n', async importOriginal => ({
  ...await importOriginal<typeof import('../../i18n')>(),
  initialLanguageReady: new Promise<void>(resolve => { loading.releaseLanguage = resolve; }),
}));
vi.mock('../../mcp', () => {
  loading.entry = true;
  return {};
});
vi.mock('../../state/bootLoader', () => ({ bootProgress: vi.fn(), bootFailed: vi.fn(), bootDone: vi.fn() }));

describe('the MCP app page', () => {
  it('loads its entry while the strings of its language are still on their way', async () => {
    await import('../../main');
    await vi.waitFor(() => expect(loading.entry).toBe(true));
    expect(document.documentElement.dataset.mcpApp).toBe('true');
    loading.releaseLanguage();
  });
});
