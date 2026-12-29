import { afterEach, describe, it, expect } from 'vitest';
import { renderHook } from '@testing-library/react';
import { useNodeSearch, useNodeUsageStats, useRecentNodes } from '../utils/nodeSearch';
import type { NodeMetadata, ObjectInfo } from '../types';

function meta(id: string, display_name: string, opts: {
  inputs?: Record<string, { type: string }>,
  category?: string,
} = {}): NodeMetadata {
  return {
    id,
    display_name,
    category: opts.category ?? 'Other',
    input_types: opts.inputs ? { required: opts.inputs as never } : undefined,
  } as NodeMetadata;
}

const info: ObjectInfo = {
  fastqc: meta('fastqc', 'FastQC', { inputs: { reads: { type: 'FASTQ' } } }),
  multiqc: meta('multiqc', 'MultiQC', { inputs: { reports: { type: 'FILE' } } }),
  bwa: meta('bwa', 'BWA align', { inputs: { reads: { type: 'FASTQ' }, ref: { type: 'FASTA' } } }),
  trimmomatic: meta('trimmomatic', 'Trimmomatic', { inputs: { reads: { type: 'FASTQ' } } }),
  note: meta('note', 'Notes', { inputs: { text: { type: 'STRING' } } }),
};

describe('useNodeSearch', () => {
  it('returns all nodes when the query is empty and no type filter is set', () => {
    const { result } = renderHook(() => useNodeSearch(info, ''));
    expect(result.current.length).toBe(Object.keys(info).length);
  });

  it('lists only the nodes that accept the type when the query is empty', () => {
    const { result } = renderHook(() => useNodeSearch(info, '', { accepts: 'FASTQ' }));
    expect(result.current.map((r) => r.meta.id).sort()).toEqual(['bwa', 'fastqc', 'trimmomatic']);
  });

  it('leaves out the queried node when it does not accept the type', () => {
    // "note" is the obvious string match for "note" but it doesn't accept FASTQ.
    const { result } = renderHook(() => useNodeSearch(info, 'note', { accepts: 'FASTQ' }));
    expect(result.current.map((r) => r.meta.id)).not.toContain('note');
  });

  it('ranks among the nodes that accept the type', () => {
    // "qc" is in fastqc and multiqc, but only fastqc consumes FASTQ.
    const { result } = renderHook(() => useNodeSearch(info, 'qc', { accepts: 'FASTQ' }));
    expect(result.current.map((r) => r.meta.id)).toEqual(['fastqc']);
  });

  it('breaks ties inside a stage by usage', () => {
    const { result } = renderHook(() => useNodeSearch(info, 'qc', { usage: { multiqc: 2 } }));
    expect(result.current.map((r) => r.meta.id)).toEqual(['multiqc', 'fastqc']);
  });
});

describe('node history before the registry loads', () => {
  afterEach(() => localStorage.clear());

  it('keeps recents and usage counts while object_info is still empty, then prunes removed nodes', () => {
    localStorage.setItem('bionodulo.recentNodes', JSON.stringify(['bwa', 'retired_tool', 'fastqc']));
    localStorage.setItem('bionodulo.nodeUsageStats', JSON.stringify({
      bwa: { count: 3, lastUsedAt: 2 }, retired_tool: { count: 9, lastUsedAt: 1 },
    }));
    const { result, rerender } = renderHook(({ objectInfo }) => ({
      recent: useRecentNodes(objectInfo),
      usage: useNodeUsageStats(objectInfo),
    }), { initialProps: { objectInfo: {} as ObjectInfo } });

    expect(JSON.parse(localStorage.getItem('bionodulo.recentNodes')!)).toEqual(['bwa', 'retired_tool', 'fastqc']);
    expect(Object.keys(JSON.parse(localStorage.getItem('bionodulo.nodeUsageStats')!))).toEqual(['bwa', 'retired_tool']);

    rerender({ objectInfo: info });

    expect(result.current.recent.recentNodes.map(node => node.id)).toEqual(['bwa', 'fastqc']);
    expect(result.current.usage.usageCounts).toEqual({ bwa: 3 });
    expect(JSON.parse(localStorage.getItem('bionodulo.recentNodes')!)).toEqual(['bwa', 'fastqc']);
    expect(Object.keys(JSON.parse(localStorage.getItem('bionodulo.nodeUsageStats')!))).toEqual(['bwa']);
  });
});
