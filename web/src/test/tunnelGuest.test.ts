import { afterEach, describe, expect, it, vi } from 'vitest';
import { isTunnelGuest } from '../auth/identity';

describe('a guest of a host', () => {
  afterEach(() => vi.unstubAllGlobals());
  const at = (address: string) => {
    const url = new URL(address);
    vi.stubGlobal('location', { ...window.location, href: url.href, hostname: url.hostname, search: url.search });
    return isTunnelGuest();
  };
  const invited = '/?workflow=11111111-2222-4333-8444-555555555555&invite=inv-1';

  it('is whoever follows an invitation through a quick tunnel', () => {
    expect(at(`https://quiet-river-1234.trycloudflare.com${invited}`)).toBe(true);
  });

  it('is not the host, the hosted editor, or someone who published their own BioNodulo through a tunnel', () => {
    expect(at(`http://localhost:8188${invited}`)).toBe(false);
    expect(at(`http://127.0.0.1:8188${invited}`)).toBe(false);
    expect(at(`https://bionodulo.com/build${invited}`)).toBe(false);
    expect(at(`https://trycloudflare.com.example.org${invited}`)).toBe(false);
    expect(at('https://quiet-river-1234.trycloudflare.com/')).toBe(false);
    expect(at('https://quiet-river-1234.trycloudflare.com/?workflow=11111111-2222-4333-8444-555555555555')).toBe(false);
  });
});
