import { beforeEach, describe, expect, it, vi } from 'vitest';

const effects = vi.hoisted(() => ({ setCollabRemoteBase: vi.fn(), requestCollab: vi.fn() }));
vi.mock('../api/remoteBase', () => ({ setCollabRemoteBase: effects.setCollabRemoteBase }));
vi.mock('../state/collabSession', () => ({ requestCollab: effects.requestCollab }));

import { deepLinkToJoin, isValidRemoteBase, joinFromDeepLink } from './deepLinkJoin';

const TUNNEL = encodeURIComponent('https://x.trycloudflare.com');

beforeEach(() => {
  effects.setCollabRemoteBase.mockClear();
  effects.requestCollab.mockClear();
});

describe('deepLinkToJoin', () => {
  it('maps an open deep link with a tunnel host to a remote join', () => {
    expect(deepLinkToJoin(`bionodulo://open?h=${TUNNEL}&w=wf1&i=tok`))
      .toEqual({ remoteBase: 'https://x.trycloudflare.com', target: { workflowId: 'wf1', inviteToken: 'tok' } });
  });

  it('follows only bionodulo://open links', () => {
    expect(deepLinkToJoin(`bionodulo://desktop-auth?h=${TUNNEL}&w=wf1`)).toBeNull();
    expect(deepLinkToJoin(`https://open/?h=${TUNNEL}&w=wf1`)).toBeNull();
    expect(deepLinkToJoin('not a link')).toBeNull();
  });

  it('reads the host where an engine leaves it in the path', () => {
    // Older Chromium gives a non-special URL no host: "bionodulo://open?..."
    // parses with an empty hostname and the path "//open".
    const RealURL = URL;
    class PathOnlyURL extends RealURL {
      get hostname() { return ''; }
      get pathname() { return '//open'; }
    }
    vi.stubGlobal('URL', PathOnlyURL);
    try {
      expect(deepLinkToJoin('bionodulo://open?w=wf1')).toEqual({ remoteBase: null, target: { workflowId: 'wf1', inviteToken: null } });
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('returns null when w is missing', () => {
    expect(deepLinkToJoin(`bionodulo://open?h=${TUNNEL}`)).toBeNull();
  });

  it('sets inviteToken to null when i is absent', () => {
    expect(deepLinkToJoin(`bionodulo://open?h=${TUNNEL}&w=wf2`))
      .toEqual({ remoteBase: 'https://x.trycloudflare.com', target: { workflowId: 'wf2', inviteToken: null } });
  });
});

describe('joinFromDeepLink', () => {
  it('joins through the tunnel host it names', () => {
    joinFromDeepLink(`bionodulo://open?h=${TUNNEL}&w=wf1&i=tok`);
    expect(effects.setCollabRemoteBase).toHaveBeenCalledWith('https://x.trycloudflare.com');
    expect(effects.requestCollab).toHaveBeenCalledWith({ type: 'join', target: { workflowId: 'wf1', inviteToken: 'tok' } });
  });

  it('joins on its own origin when the host is not a quick tunnel', () => {
    joinFromDeepLink(`bionodulo://open?h=${encodeURIComponent('https://evil.com')}&w=wf1`);
    expect(effects.setCollabRemoteBase).toHaveBeenCalledWith(null);
    expect(effects.requestCollab).toHaveBeenCalledWith({ type: 'join', target: { workflowId: 'wf1', inviteToken: null } });
  });

  it('does nothing for a link it cannot follow', () => {
    joinFromDeepLink('bionodulo://open?i=tok');
    expect(effects.requestCollab).not.toHaveBeenCalled();
  });
});

describe('isValidRemoteBase', () => {
  it('accepts https trycloudflare.com hosts', () => {
    expect(isValidRemoteBase('https://x.trycloudflare.com')).toBe(true);
    expect(isValidRemoteBase('https://abc-def.trycloudflare.com')).toBe(true);
  });

  it('rejects http', () => {
    expect(isValidRemoteBase('http://x.trycloudflare.com')).toBe(false);
  });

  it('rejects non-trycloudflare hosts', () => {
    expect(isValidRemoteBase('https://evil.com')).toBe(false);
    expect(isValidRemoteBase('https://trycloudflare.com.evil.com')).toBe(false);
    // Fragment/path that merely contains the allowed domain must not fool the check —
    // the parsed hostname is evil.com, not trycloudflare.com.
    expect(isValidRemoteBase('https://evil.com/#.trycloudflare.com')).toBe(false);
    expect(isValidRemoteBase('https://x.trycloudflare.com.evil.com')).toBe(false);
  });

  it('rejects null', () => {
    expect(isValidRemoteBase(null)).toBe(false);
  });
});
