import { describe, expect, it } from 'vitest';
import { collabSessionReducer, type CollabSessionEvent } from '../collab/session/useCollabSession';
import { IDLE_COLLAB_SESSION, sessionSharesRoom, type CollabSessionState } from '../state/collabSession';

// A session remembers every workflow it made a link for, not the last one only:
// with one slot the first of two shared workflows was treated as view-only. The
// nearest wrong fix — appending every invitation — would make a person who
// follows two links into other people's rooms the writer of the first of them,
// because the join path puts somebody else's room into `invite` too.

const run = (events: CollabSessionEvent[], from: CollabSessionState = IDLE_COLLAB_SESSION) =>
  events.reduce(collabSessionReducer, from);

const link = (workflowId: string) => ({ workflowId, inviteToken: `inv-${workflowId}` });

describe('the workflows a session made a link for', () => {
  it('holds both after two links of one\'s own, and the first is still the person\'s own', () => {
    const session = run([
      { type: 'started' },
      { type: 'opened', joined: { workflowId: 'theirs', role: 'viewer' }, invite: link('theirs') },
      { type: 'opened', invite: link('mine-1') },
      { type: 'opened', invite: link('mine-2') },
    ]);

    expect(session.shared).toEqual(['mine-1', 'mine-2']);
    expect(sessionSharesRoom(session, 'mine-1')).toBe(true);
    expect(sessionSharesRoom(session, 'mine-2')).toBe(true);
    // The room they joined as a viewer is not one they share.
    expect(sessionSharesRoom(session, 'theirs')).toBe(false);
  });

  it('leaves out a room joined as somebody else\'s guest, however many links are followed', () => {
    const session = run([
      { type: 'started' },
      { type: 'opened', joined: { workflowId: 'first', role: 'viewer' }, invite: link('first') },
      { type: 'opened', joined: { workflowId: 'second', role: 'viewer' }, invite: link('second') },
    ]);

    expect(session.shared).toEqual([]);
    expect(sessionSharesRoom(session, 'first')).toBe(false);
    expect(sessionSharesRoom(session, 'second')).toBe(false);
  });

  it('names a workflow once, and starts again at another backend', () => {
    const twice = run([
      { type: 'started' },
      { type: 'opened', invite: link('mine') },
      { type: 'opened', invite: link('mine') },
    ]);
    expect(twice.shared).toEqual(['mine']);

    // A session is with one backend: the rooms known at another one go with them.
    const host = { base: 'https://x.trycloudflare.com', guest: null };
    expect(run([{ type: 'opened', host, invite: link('there') }], twice).shared).toEqual(['there']);
  });

  it('is empty again once the session ends', () => {
    const active = run([{ type: 'started' }, { type: 'opened', invite: link('mine') }]);

    expect(run([{ type: 'left' }], active).shared).toEqual([]);
  });

  it('says nothing about a workflow the session never made a link for', () => {
    const session = run([{ type: 'started' }, { type: 'opened', invite: link('mine') }]);

    expect(sessionSharesRoom(session, 'another')).toBe(false);
  });
});
