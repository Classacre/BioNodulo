import { describe, expect, it } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import type { NodeMetadata } from '../types';
import {
  ALWAYS_SHOWN_PARAMS, drawnParams, isParamChanged, partitionParams, sameParamLayers, type ParamLayers,
} from '../utils/paramVisibility';

const catalogue = normalizeObjectInfo(rawMetadata);
const keys = (layers: ParamLayers) => ({
  shown: layers.shown.map(entry => entry.key),
  more: layers.more.map(entry => entry.key),
  advanced: layers.advanced.map(entry => entry.key),
});

const tool: NodeMetadata = {
  id: 'tool', display_name: 'Tool', category: 'utils',
  input_types: {
    required: { reads: { type: 'FASTQ' }, mode: { type: 'STRING', options: ['fast', 'slow'], default: 'fast' } },
    optional: {
      a: { type: 'INT', default: 1 }, b: { type: 'STRING', default: '' }, c: { type: 'BOOLEAN', default: false },
      d: { type: 'FLOAT', default: 0.5 }, e: { type: 'STRING', default: 'x', advanced: true },
      f: { type: 'JSON', default: { keep: true }, advanced: true },
    },
  },
};

describe('partitionParams', () => {
  it('shows String Operations as its operation and string, with every other field under "more"', () => {
    const meta = catalogue.string_operations;
    const layers = keys(partitionParams(meta, { operation: 'concat' }, [], 'compact'));
    expect(layers.shown).toEqual(['operation', 'string']);
    expect(layers.more).toEqual([
      'string_b', 'delimiter', 'old', 'new', 'start', 'end', 'pattern', 'replacement',
      'index', 'group', 'count', 'substring', 'prefix', 'suffix',
    ]);
    expect(layers.advanced).toEqual([]);
  });

  it('moves a parameter the user changed to the shown layer, in catalogue order', () => {
    const meta = catalogue.string_operations;
    const layers = keys(partitionParams(meta, { operation: 'replace', count: 2, delimiter: '' }, [], 'compact'));
    expect(layers.shown).toEqual(['operation', 'string', 'count']);
    // Set to its default is not a change.
    expect(layers.more).toContain('delimiter');
  });

  it('shows a linked parameter and a parameter the user keeps on the node', () => {
    const layers = keys(partitionParams(tool, {}, ['b'], 'compact', ['e']));
    expect(layers.shown).toEqual(['mode', 'b', 'e']);
    expect(layers.more).toEqual(['a', 'c', 'd']);
    expect(layers.advanced).toEqual(['f']);
  });

  it('puts the advanced parameters behind "Advanced"', () => {
    const layers = keys(partitionParams(tool, {}, [], 'compact'));
    expect(layers).toEqual({ shown: ['mode'], more: ['a', 'b', 'c', 'd'], advanced: ['e', 'f'] });
  });

  it(`shows every field of a node with ${ALWAYS_SHOWN_PARAMS} or fewer`, () => {
    const fastp = catalogue.fastp;
    const layers = keys(partitionParams(fastp, {}, [], 'compact'));
    expect(layers.shown).toEqual(['threads', 'compression', 'qualified_quality_phred', 'cut_front', 'cut_tail', 'length_required']);
    expect(layers.more).toEqual([]);
    expect(layers.advanced).toEqual([]);
  });

  it('shows everything with "Parameters on nodes: All"', () => {
    const layers = keys(partitionParams(tool, {}, [], 'all'));
    expect(layers.shown).toEqual(['mode', 'a', 'b', 'c', 'd', 'e', 'f']);
    expect(layers.more).toEqual([]);
  });

  it('leaves out a parameter whose display rule does not match', () => {
    const meta: NodeMetadata = {
      id: 'vep', display_name: 'VEP', category: 'variants',
      input_types: { optional: {
        format: { type: 'STRING', options: ['vcf', 'hgvs'], default: 'vcf' },
        variants: { type: 'STRING', multiline: true, displayOptions: { show: { format: ['hgvs'] } } },
        ...Object.fromEntries(['p1', 'p2', 'p3', 'p4', 'p5', 'p6'].map(key => [key, { type: 'INT', default: 0 }])),
      } },
    };
    expect(keys(partitionParams(meta, {}, [], 'all')).shown).not.toContain('variants');
    // Switched on by the changed format, it comes up beside it.
    expect(keys(partitionParams(meta, { format: 'hgvs' }, [], 'compact')).shown).toEqual(['format', 'variants']);
  });
});

describe('isParamChanged', () => {
  it('counts a stored value other than the default, not the default or an unset one', () => {
    const spec = { type: 'INT', default: 4 };
    expect(isParamChanged({ n: 5 }, 'n', spec)).toBe(true);
    expect(isParamChanged({ n: 4 }, 'n', spec)).toBe(false);
    expect(isParamChanged({ n: '4' }, 'n', spec)).toBe(false);
    expect(isParamChanged({ n: undefined }, 'n', spec)).toBe(false);
    expect(isParamChanged({}, 'n', spec)).toBe(false);
    expect(isParamChanged({ j: { keep: true } }, 'j', { type: 'JSON', default: { keep: true } })).toBe(false);
    expect(isParamChanged({ j: { keep: false } }, 'j', { type: 'JSON', default: { keep: true } })).toBe(true);
    expect(isParamChanged({ s: 'x' }, 's', { type: 'STRING' })).toBe(true);
  });
});

describe('drawnParams', () => {
  const layers = partitionParams(tool, {}, [], 'compact');
  it('draws the layers that are open', () => {
    expect(drawnParams(layers, undefined).map(entry => entry.key)).toEqual(['mode']);
    expect(drawnParams(layers, 'more').map(entry => entry.key)).toEqual(['mode', 'a', 'b', 'c', 'd']);
    expect(drawnParams(layers, 'all').map(entry => entry.key)).toEqual(['mode', 'a', 'b', 'c', 'd', 'e', 'f']);
  });

  it('opens "Advanced" with the node when nothing else is hidden', () => {
    const onlyAdvanced = partitionParams(tool, { a: 2, b: 'y', c: true, d: 1 }, [], 'compact');
    expect(onlyAdvanced.more).toEqual([]);
    expect(drawnParams(onlyAdvanced, 'more').map(entry => entry.key)).toEqual(['mode', 'a', 'b', 'c', 'd', 'e', 'f']);
  });

  it('compares layers by their parameters', () => {
    expect(sameParamLayers(layers, partitionParams(tool, {}, [], 'compact'))).toBe(true);
    expect(sameParamLayers(layers, partitionParams(tool, { a: 3 }, [], 'compact'))).toBe(false);
  });
});
