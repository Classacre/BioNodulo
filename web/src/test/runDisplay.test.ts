import { beforeEach, describe, expect, it } from 'vitest';
import i18n, { setLanguage } from '../i18n';
import type { NodeStatus, ObjectInfo, RunRecord, Workflow } from '../types';
import {
  formatRunTime, nodeNamingKey, nodeNamingsOf, nodeTitle, runDisplayStatus, runDurationMs, runStatusLabel, runTitle,
  type RunDisplayStatus,
} from '../utils/runDisplay';
import { formatClock, formatDateClock } from '../utils/runTime';

function run(status: string, node_statuses: NodeStatus[] = []): Pick<RunRecord, 'status' | 'node_statuses'> {
  return { status: status as RunRecord['status'], node_statuses };
}

const catalog = {
  string_primitive: { display_name: 'String' },
  samtools_sort: { display_name: 'Samtools Sort' },
} as unknown as ObjectInfo;

beforeEach(async () => {
  await setLanguage('en');
});

describe('run status words', () => {
  it.each([
    ['pending', 'queued', 'Queued'],
    ['running', 'running', 'Running'],
    ['completed', 'finished', 'Finished'],
    ['error', 'failed', 'Failed'],
    ['failed', 'failed', 'Failed'],
    ['cancelled', 'cancelled', 'Cancelled'],
    ['interrupted', 'interrupted', 'Stopped by restart'],
    ['dry_run', 'dryRun', 'Dry run'],
  ])('a run the engine calls %s reads %s (%s)', (status, display, label) => {
    expect(runDisplayStatus(run(status))).toBe(display);
    expect(runStatusLabel(i18n.t, display as RunDisplayStatus)).toBe(label);
  });

  it('calls a cancelled run whose nodes were stopped by a restart stopped by restart, not cancelled', () => {
    expect(runDisplayStatus(run('cancelled', [
      { node_id: 'a', status: 'completed' },
      { node_id: 'b', status: 'skipped', skip_reason: 'interrupted' },
    ]))).toBe('interrupted');
    expect(runDisplayStatus(run('cancelled', [{ node_id: 'b', status: 'skipped', skip_reason: 'cancelled' }]))).toBe('cancelled');
  });

  it('never uses the engine words error, Errors or Completed', async () => {
    for (const language of ['en', 'es']) {
      await setLanguage(language);
      const labels = (['queued', 'running', 'finished', 'failed', 'cancelled', 'interrupted', 'dryRun'] as const)
        .map(status => runStatusLabel(i18n.t, status));
      expect(labels.join(' ')).not.toMatch(/\berror\b|Errors|Completed|Errores|Completada/);
    }
  });
});

describe('runTitle', () => {
  const now = new Date(2026, 10, 24, 15, 0, 0);

  it('names the workflow and the local time of day for a run of today', () => {
    const start = new Date(2026, 10, 24, 9, 58, 38).toISOString();
    expect(runTitle({ workflow_name: 'RNA-seq', start_time: start }, i18n.t, 'en', now))
      .toBe(`RNA-seq · ${formatClock(start, 'en')}`);
  });

  it('adds the date for a run of another day, and falls back to the end time and an untitled name', () => {
    const end = new Date(2026, 10, 20, 7, 1, 44).toISOString();
    expect(runTitle({ workflow_name: '', end_time: end }, i18n.t, 'en', now))
      .toBe(`Untitled workflow · ${formatDateClock(end, 'en')}`);
    expect(formatRunTime(end, 'en', now)).toBe(formatDateClock(end, 'en'));
  });

  it('is the name alone while a run has no time', () => {
    expect(runTitle({ workflow_name: 'Queued one' }, i18n.t, 'en', now)).toBe('Queued one');
  });
});

describe('nodeTitle', () => {
  it('prefers the title the node has in the run workflow', () => {
    expect(nodeTitle('string_primitive_1a2b3c4d', { naming: { title: ' Sample name ', type: 'string_primitive' }, objectInfo: catalog }))
      .toBe('Sample name');
  });

  it('falls back to the display name of its type', () => {
    expect(nodeTitle('n1', { naming: { type: 'samtools_sort' }, objectInfo: catalog })).toBe('Samtools Sort');
    expect(nodeTitle('n1', { type: 'samtools_sort', objectInfo: catalog })).toBe('Samtools Sort');
  });

  it('reads the type from an id with a timestamp or hex suffix when nothing else names the node', () => {
    expect(nodeTitle('string_primitive_1794274620191', { objectInfo: catalog })).toBe('String');
    expect(nodeTitle('samtools_sort_0a1b2c3d', { objectInfo: catalog })).toBe('Samtools Sort');
  });

  it('spells an unknown type or id with spaces and without its numeric suffix', () => {
    expect(nodeTitle('n1', { type: 'my_custom_tool' })).toBe('my custom tool');
    expect(nodeTitle('my_custom_tool_1794274620191')).toBe('my custom tool');
    expect(nodeTitle('align')).toBe('align');
  });
});

describe('runDurationMs', () => {
  it('uses the reported duration, else start to end, else nothing', () => {
    expect(runDurationMs({ duration_ms: 2500 })).toBe(2500);
    expect(runDurationMs({ start_time: '2026-11-24T10:00:00Z', end_time: '2026-11-24T10:00:03Z' })).toBe(3000);
    expect(runDurationMs({ start_time: '2026-11-24T10:00:03Z', end_time: '2026-11-24T10:00:00Z' })).toBeNull();
    expect(runDurationMs({})).toBeNull();
  });
});

describe('the node names of the open tabs', () => {
  const tab = (title: string, threads: number): Pick<Workflow, 'nodes'> => ({
    nodes: [
      { id: 'align_0a1b2c3d', type: 'bwa_mem', position: [0, 0], params: { threads }, ui: { title } },
      { id: 'sort_0a1b2c3d', type: 'samtools_sort', position: [200, 0], params: {} },
    ],
  });

  it('read the same after an edit that names nothing, so the map is not rebuilt', () => {
    expect(nodeNamingKey([tab('Align', 8)])).toBe(nodeNamingKey([tab('Align', 16)]));
    expect(nodeNamingKey([tab('Align', 8)])).not.toBe(nodeNamingKey([tab('Align reads', 8)]));
  });

  it('give each node its title and type', () => {
    expect([...nodeNamingsOf(nodeNamingKey([tab(' Align ', 8)]))]).toEqual([
      ['align_0a1b2c3d', { title: 'Align', type: 'bwa_mem' }],
      ['sort_0a1b2c3d', { type: 'samtools_sort' }],
    ]);
  });
});
