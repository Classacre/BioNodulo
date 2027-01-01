import { renderHook } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { CloudRows } from './cloudSaveQueue';
import { useFollowSaved } from './useFollowSaved';

const unit = vi.hoisted(() => ({ stop: vi.fn(), followSaved: vi.fn() }));
vi.mock('./followSaved', () => ({ followSaved: unit.followSaved }));

type Props = Parameters<typeof useFollowSaved>[0];
const rows = { queue: {}, adopt: () => undefined } as unknown as CloudRows;
const member = { teamId: 't' };
const workflows: Props['workflows'] = { current: [] };
const props = (patch: Partial<Props> = {}): Props => (
  { rows, restored: true, member, id: 'wf', workflows, readRuns: async () => true, ...patch }
);
/** The unit is loaded by now, if anything asked for it. */
const loaded = async () => { await import('./followSaved'); await Promise.resolve(); };

beforeEach(() => { unit.stop.mockReset(); unit.followSaved.mockReset().mockReturnValue(unit.stop); });

describe('following the open tab', () => {
  it.each<[string, Partial<Props>]>([
    ['outside the hosted editor', { rows: null }],
    ['while the tabs are restored, or the account or the team is changing', { restored: false }],
    ['for a guest on a share link', { member: null }],
    ['before the team is known', { member: { teamId: undefined } }],
    ['without an open tab', { id: undefined }],
  ])('does not happen %s, and ends when it comes to that', async (_when, patch) => {
    const view = renderHook(useFollowSaved, { initialProps: props(patch) });
    await loaded();
    expect(unit.followSaved).not.toHaveBeenCalled();
    view.rerender(props());
    await loaded();
    expect(unit.followSaved).toHaveBeenCalledOnce();
    view.rerender(props(patch));
    expect(unit.stop).toHaveBeenCalledOnce();
  });

  it('does not begin for a tab that was left while the unit was loading', async () => {
    const view = renderHook(useFollowSaved, { initialProps: props() });
    view.unmount();
    await loaded();
    expect(unit.followSaved).not.toHaveBeenCalled();
  });
});
