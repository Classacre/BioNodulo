import { afterEach, describe, expect, it, vi } from 'vitest';
import { buildCloudLandingUrl } from './shareLinks';
import { resolveTunnelBase } from './tunnelBase';

const apiPost = vi.hoisted(() => vi.fn());

vi.mock('../api/client', () => ({ apiPost }));

const URL1 = 'https://first-light.trycloudflare.com';
const URL2 = 'https://second-wind.trycloudflare.com';

describe('resolveTunnelBase', () => {
  afterEach(() => {
    apiPost.mockReset();
  });

  it('uses the address the room answer carries and starts no tunnel', async () => {
    await expect(resolveTunnelBase(URL1)).resolves.toBe(URL1);
    expect(apiPost).not.toHaveBeenCalled();
  });

  it('asks the tunnel route when the room answer has no address', async () => {
    apiPost.mockResolvedValueOnce({ public_url: URL2, provider: 'cloudflare' });

    await expect(resolveTunnelBase(null)).resolves.toBe(URL2);
    expect(apiPost).toHaveBeenCalledWith('/api/collab/tunnel', undefined, { collabHost: null });
  });

  it('gives null when no tunnel can be had', async () => {
    apiPost.mockRejectedValueOnce(new Error('HTTP 503 Service Unavailable'));
    await expect(resolveTunnelBase(undefined)).resolves.toBeNull();

    apiPost.mockResolvedValueOnce(undefined);
    await expect(resolveTunnelBase('')).resolves.toBeNull();

    apiPost.mockResolvedValueOnce({ public_url: null });
    await expect(resolveTunnelBase(null)).resolves.toBeNull();
  });

  it('builds the second invite of a page session on the new tunnel after the first one died', async () => {
    const invite = (tunnelBase: string, inviteToken: string) =>
      buildCloudLandingUrl({ cloudHost: 'https://cloud.example', tunnelBase, workflowId: 'wf-b', inviteToken });

    // First share: the backend owns a live tunnel and says so in the room answer.
    const first = await resolveTunnelBase(URL1);
    expect(first).toBe(URL1);
    expect(apiPost).not.toHaveBeenCalled();

    // cloudflared died; the next room answer carries no address and the tunnel route starts a new one.
    apiPost.mockResolvedValueOnce({ public_url: URL2 });
    const second = await resolveTunnelBase(null);

    expect(apiPost).toHaveBeenCalledTimes(1);
    expect(apiPost).toHaveBeenCalledWith('/api/collab/tunnel', undefined, { collabHost: null });
    expect(second).toBe(URL2);
    const link = invite(second!, 'invite-2');
    expect(link).toContain(encodeURIComponent(URL2));
    expect(link).not.toContain(encodeURIComponent(URL1));
  });
});
