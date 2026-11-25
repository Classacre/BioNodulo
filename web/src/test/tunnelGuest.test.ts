import { afterEach, describe, expect, it, vi } from 'vitest';
import { isTunnelGuest } from '../auth/identity';

describe('a guest of a host', () => {
  afterEach(() => vi.unstubAllGlobals());
  const at = (hostname: string) => {
    vi.stubGlobal('location', { ...window.location, hostname });
    return isTunnelGuest();
  };

  it('is whoever opens the editor through a quick tunnel, never the host or the hosted editor', () => {
    expect(at('quiet-river-1234.trycloudflare.com')).toBe(true);
    expect(at('localhost')).toBe(false);
    expect(at('127.0.0.1')).toBe(false);
    expect(at('bionodulo.com')).toBe(false);
    expect(at('trycloudflare.com.example.org')).toBe(false);
  });
});
