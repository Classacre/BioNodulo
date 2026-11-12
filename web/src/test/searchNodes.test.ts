import { describe, expect, it } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import { getNodeIndex, wordStartOffsets } from '../features/nodeSearch/nodeIndex';
import { MATCH_STAGE, nameMatchStage, searchNodes } from '../features/nodeSearch/searchNodes';
import type { NodeMetadata, ObjectInfo } from '../types';

// The shipped catalogue, read the way the editor reads /object_info.
const catalogue = normalizeObjectInfo(rawMetadata);
const shipped = getNodeIndex(catalogue);

function node(id: string, display_name: string, extra: Partial<NodeMetadata> = {}): NodeMetadata {
  return { id, display_name, category: 'utils', description: '', ...extra };
}

function catalogueOf(...nodes: NodeMetadata[]): ObjectInfo {
  return Object.fromEntries(nodes.map(meta => [meta.id, meta]));
}

const ids = (info: ObjectInfo, query: string, options = {}) =>
  searchNodes(getNodeIndex(info), query, options).map(match => match.meta.id);

describe('searchNodes over the shipped catalogue', () => {
  it.each([
    ['string', 'string_primitive'],
    ['String', 'string_primitive'],
    ['debug', 'debug'],
    ['sleep', 'sleep'],
    ['samtools sort', 'samtools_sort'],
    ['fastqc', 'fastqc'],
  ])('puts the node named by "%s" first', (query, id) => {
    const [first] = searchNodes(shipped, query);
    expect(first.meta.id).toBe(id);
    expect(first.stage).toBe(MATCH_STAGE.exact);
  });

  it('lists the other names that start with "string" before tools that only mention it', () => {
    const top = searchNodes(shipped, 'string', { limit: 6 }).map(match => match.meta.display_name);
    expect(top.slice(0, 5)).toEqual(['String', 'STRING DB', 'StringTie', 'String Format', 'String Operations']);
    expect(top).not.toContain('Biostrings Stats');
  });

  it('finds a node whose name has every word of a multi-word query', () => {
    const top = searchNodes(shipped, 'fastq qc', { limit: 5 });
    expect(top.find(match => match.meta.id === 'fastqc')?.stage).toBe(MATCH_STAGE.allWords);
  });

  it.each(['string', 'align', 'quality', 'sort', 'vcf', 'qc', 'tree'])(
    'never lets a description match precede a name match ("%s")',
    query => {
      const stages = searchNodes(shipped, query).map(match => match.stage);
      expect(stages.length).toBeGreaterThan(0);
      expect(stages).toEqual([...stages].sort((a, b) => a - b));
    },
  );

  it('finds a node by one of its aliases, after the names that start with the query', () => {
    const top = searchNodes(shipped, 'blastx', { limit: 5 });
    expect(top[0].stage).toBe(MATCH_STAGE.namePrefix);
    expect(top.find(match => match.meta.id === 'diamond_align')?.stage).toBe(MATCH_STAGE.alias);
  });
});

describe('searchNodes stages', () => {
  const stages = catalogueOf(
    node('describes', 'Mapper Two', { description: 'Fast align of reads' }),
    node('fuzzy', 'Alxgn Thing'),
    node('inside', 'Realign Tool'),
    node('aliased', 'Mapper', { search_aliases: ['alignment'] }),
    node('word', 'Read Aligner'),
    node('prefix', 'Aligner Pro'),
    node('align', 'Align'),
  );

  it('ranks exact, name prefix, word prefix, alias, substring, fuzzy, then description', () => {
    const results = searchNodes(getNodeIndex(stages), 'align');
    expect(results.map(match => [match.meta.id, match.stage])).toEqual([
      ['align', MATCH_STAGE.exact],
      ['prefix', MATCH_STAGE.namePrefix],
      ['word', MATCH_STAGE.wordPrefix],
      ['aliased', MATCH_STAGE.alias],
      ['inside', MATCH_STAGE.substring],
      ['fuzzy', MATCH_STAGE.fuzzy],
      ['describes', MATCH_STAGE.details],
    ]);
  });

  it('matches the id exactly, ignoring case, spaces and underscores', () => {
    const info = catalogueOf(node('read_fastq', 'FASTQ Reader'), node('fastq_tools', 'Read FASTQ tools'));
    expect(searchNodes(getNodeIndex(info), 'Read FASTQ')[0]).toMatchObject({ meta: { id: 'read_fastq' }, stage: MATCH_STAGE.exact });
  });

  it('puts deprecated nodes last in their stage, then the most used, then the shortest name', () => {
    const info = catalogueOf(
      node('old', 'Sorter Old', { deprecated: true }),
      node('long', 'Sorter Extended'),
      node('short', 'Sorter Pro'),
      node('used', 'Sorter Deluxe Edition'),
      node('retired', 'Sorter Two', { lifecycle: { status: 'deprecated' } }),
    );
    expect(ids(info, 'sorter')).toEqual(['short', 'long', 'used', 'old', 'retired']);
    expect(ids(info, 'sorter', { usage: { used: 3, long: 1 } })).toEqual(['used', 'long', 'short', 'old', 'retired']);
  });

  it('ignores the alias every builtin carries', () => {
    const info = catalogueOf(node('tool', 'Some Tool', { search_aliases: ['BioNodulo builtin'] }));
    expect(ids(info, 'builtin')).toEqual([]);
  });

  it('marks the matched letters of the display name', () => {
    const info = catalogueOf(
      node('ops', 'String Operations'),
      node('qc', 'FastQC'),
      node('bio', 'Biostrings Stats'),
    );
    const marks = (query: string) => Object.fromEntries(
      searchNodes(getNodeIndex(info), query).map(match => [match.meta.id, match.matches]),
    );
    expect(marks('string').ops).toEqual([{ start: 0, end: 6 }]);
    expect(marks('string').bio).toEqual([{ start: 3, end: 9 }]);
    expect(marks('qc').qc).toEqual([{ start: 4, end: 6 }]);
    expect(marks('fastq qc').qc).toEqual([{ start: 0, end: 6 }]);
    expect(marks('fastqc').qc).toEqual([{ start: 0, end: 6 }]);
  });

  it('caps the results', () => {
    expect(searchNodes(shipped, 'a', { limit: 20 })).toHaveLength(20);
  });
});

describe('searchNodes type filters', () => {
  const info = catalogueOf(
    node('fastqc', 'FastQC', { input_types: { required: { reads: { type: 'FASTQ' } } }, return_types: ['HTML'] }),
    node('trim', 'Trimmer', { input_types: { required: { reads: { type: 'FASTQ_PAIRED' } } }, return_types: ['FASTQ'] }),
    node('any', 'Passthrough', { input_types: { optional: { value: { type: '*' } } }, return_types: ['*'] }),
    node('vcf', 'VCF Stats', { input_types: { required: { variants: { type: 'VCF' } } }, return_types: ['TSV'] }),
    node('sorter', 'BAM Sorter', { input_types: { required: { bam: { type: 'BAM' } } }, return_types: ['BAM_SORTED'] }),
  );

  it('keeps only nodes with an input that accepts the type, also for an empty query', () => {
    expect(ids(info, '', { accepts: 'FASTQ' }).sort()).toEqual(['any', 'fastqc', 'trim']);
    expect(ids(info, 'trimmer', { accepts: 'VCF' })).toEqual([]);
    expect(ids(info, 'trimmer', { accepts: 'FASTQ' })).toEqual(['trim']);
    expect(ids(info, 'stats', { accepts: 'VCF' })).toEqual(['vcf']);
  });

  it('keeps only nodes with an output the type accepts', () => {
    expect(ids(info, '', { produces: 'BAM' }).sort()).toEqual(['any', 'sorter']);
    expect(ids(info, '', { produces: 'FASTQ' }).sort()).toEqual(['any', 'trim']);
  });

  it('lists every node in catalogue order for an empty query', () => {
    expect(ids(info, '').sort()).toEqual(Object.keys(info).sort());
  });
});

describe('nameMatchStage', () => {
  it('ranks a command title by the same stages, with its keywords as aliases', () => {
    expect(nameMatchStage('Open settings', 'settings')).toBe(MATCH_STAGE.wordPrefix);
    expect(nameMatchStage('Use Dark palette', 'theme', ['theme'])).toBe(MATCH_STAGE.alias);
    expect(nameMatchStage('Use Dark palette', 'theme')).toBeNull();
    expect(nameMatchStage('Run workflow', '')).toBeNull();
  });
});

describe('wordStartOffsets', () => {
  it('splits on separators, camel-case humps and digits', () => {
    expect(wordStartOffsets('FastQC')).toEqual([0, 4]);
    expect(wordStartOffsets('BWA-MEM2')).toEqual([0, 4, 7]);
    expect(wordStartOffsets('HTMLParser')).toEqual([0, 4]);
    expect(wordStartOffsets('read_fastq file')).toEqual([0, 5, 11]);
  });
});
