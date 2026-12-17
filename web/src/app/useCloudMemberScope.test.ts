import { act, renderHook } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, describe, expect, it } from 'vitest';
import { cloudInviteSessionAtom, type CloudInviteSession } from '../auth/inviteSession';
import type { CloudConfig } from '../state/appAtoms';
import { useCloudMemberScope } from './useCloudMemberScope';

const config = { editorMode: true, cloudMode: true, user: { id: 'user' }, team: { id: 'team' } } as unknown as CloudConfig;
const invite = (member: boolean) => ({ workflowId: 'wf', member, role: 'editor' }) as unknown as CloudInviteSession;

afterEach(() => { getDefaultStore().set(cloudInviteSessionAtom, null); });

describe('whom the page acts for in the cloud', () => {
  it('is the configured account and team, also for a member who came through an invite', () => {
    const { result } = renderHook(() => useCloudMemberScope(config));
    expect(result.current).toEqual({ invite: null, guestInvite: null, member: { userId: 'user', teamId: 'team' } });
    act(() => { getDefaultStore().set(cloudInviteSessionAtom, invite(true)); });
    expect(result.current.member).toEqual({ userId: 'user', teamId: 'team' });
    expect(result.current.guestInvite).toBeNull();
  });

  it('is nobody of the team for a guest of an invite', () => {
    const guest = invite(false);
    getDefaultStore().set(cloudInviteSessionAtom, guest);
    const { result } = renderHook(() => useCloudMemberScope(config));
    expect(result.current).toEqual({ invite: guest, guestInvite: guest, member: null });
  });
});
