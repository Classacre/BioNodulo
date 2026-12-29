import { describe, expect, it } from 'vitest';
import { stubThrowingStorage } from './helpers/storage';

import { MAX_OPEN_WORKFLOWS, readOpenWorkflowRecord, readOpenWorkflows, writeOpenWorkflows } from '../state/openWorkflows';

/**
 * Reopening the editor kept restoring tabs the user had closed. The first
 * attempt recorded dismissals, which could never be authoritative: anything
 * closed before that shipped was never recorded, so it came back regardless.
 * Recording what is OPEN inverts it — a tab closed at any point is simply
 * absent from the set.
 */
describe('open workflow tabs', () => {
  it('restores exactly what was open', () => {
    writeOpenWorkflows(['a', 'b']);

    expect(readOpenWorkflows()).toEqual(['a', 'b']);
  });

  it('keeps remembered tabs isolated by account and team', () => {
    writeOpenWorkflows(['team-a-tab'], 'user-a.team-a');
    expect(readOpenWorkflows('user-a.team-a')).toEqual(['team-a-tab']);
    expect(readOpenWorkflows('user-a.team-b')).toBeNull();
    expect(readOpenWorkflows('user-b.team-a')).toBeNull();
  });

  it('distinguishes "never recorded" from "everything closed"', () => {
    // The difference decides whether the editor falls back to recent work or
    // honours an empty desk. Conflating them is what resurrected closed tabs.
    expect(readOpenWorkflows()).toBeNull();

    writeOpenWorkflows([]);
    expect(readOpenWorkflows()).toEqual([]);
  });

  it('forgets a tab once it is no longer in the set', () => {
    writeOpenWorkflows(['a', 'b']);
    writeOpenWorkflows(['a']);

    expect(readOpenWorkflows()).toEqual(['a']);
  });

  it('does not store duplicates', () => {
    writeOpenWorkflows(['a', 'a', 'b']);

    expect(readOpenWorkflows()).toEqual(['a', 'b']);
  });

  it('drops empty ids rather than restoring a phantom tab', () => {
    writeOpenWorkflows(['a', '', 'b']);

    expect(readOpenWorkflows()).toEqual(['a', 'b']);
  });

  it('caps what it restores', () => {
    writeOpenWorkflows(Array.from({ length: 100 }, (_, i) => `w${i}`), undefined, 'w99');

    expect(readOpenWorkflows()).toHaveLength(MAX_OPEN_WORKFLOWS);
    expect(readOpenWorkflows()).toContain('w99');
    expect(readOpenWorkflowRecord()?.activeId).toBe('w99');
  });

  it('retains all ordinary open tabs and their selected document', () => {
    const ids = Array.from({ length: 17 }, (_, i) => `w${i}`);
    writeOpenWorkflows(ids, 'user-a.team-a', 'w16');
    expect(readOpenWorkflowRecord('user-a.team-a')).toEqual({ version: 1, openIds: ids, activeId: 'w16' });
    expect(JSON.parse(localStorage.getItem('bionodulo.workflows.open.user-a.team-a')!)).toEqual({
      version: 1, openIds: ids, activeId: 'w16',
    });
  });

  it('accepts legacy arrays without assigning an invented selection or migrating on read', () => {
    const legacy = JSON.stringify(['a', 'b']);
    localStorage.setItem('bionodulo.workflows.open', legacy);
    expect(readOpenWorkflowRecord()).toEqual({ version: 1, openIds: ['a', 'b'], activeId: null });
    expect(localStorage.getItem('bionodulo.workflows.open')).toBe(legacy);
  });

  it('rejects malformed IDs and a selection outside the open set', () => {
    localStorage.setItem('bionodulo.workflows.open', JSON.stringify({
      version: 1, openIds: ['a', '', ' ', null, false, 'x'.repeat(257), 'a', 'b'], activeId: 'outside',
    }));
    expect(readOpenWorkflowRecord()).toEqual({ version: 1, openIds: ['a', 'b'], activeId: null });
  });

  it('does not parse oversized records or unknown future formats as open sessions', () => {
    localStorage.setItem('bionodulo.workflows.open', JSON.stringify({ version: 2, openIds: ['a'] }));
    expect(readOpenWorkflowRecord()).toBeNull();
    localStorage.setItem('bionodulo.workflows.open', ' '.repeat(65537));
    expect(readOpenWorkflowRecord()).toBeNull();
  });

  it('performs no reads or writes for a blocked scope', () => {
    writeOpenWorkflows(['guest'], null, 'guest');
    expect(readOpenWorkflowRecord(null)).toBeNull();
    expect(localStorage.length).toBe(0);
  });

  it('falls back to recent work when storage is unusable', () => {
    // Returning [] here would show an empty editor and read as lost work.
    stubThrowingStorage('getItem');

    expect(readOpenWorkflows()).toBeNull();
  });

  it('falls back when the stored value is corrupt', () => {
    localStorage.setItem('bionodulo.workflows.open', '{not json');

    expect(readOpenWorkflows()).toBeNull();
  });

  it('survives a write failing', () => {
    stubThrowingStorage('setItem');

    expect(() => writeOpenWorkflows(['a'])).not.toThrow();
  });
});
