import { describe, expect, it } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import { paramLabel } from '../utils/paramLabels';

describe('paramLabel', () => {
  it.each([
    ['qualified_quality_phred', 'Qualified quality Phred'],
    ['string_b', 'String b'],
    ['log_level', 'Log level'],
    ['show_type', 'Show type'],
    ['charts_workdir', 'Charts workdir'],
    ['sample_id', 'Sample ID'],
    ['sample_ids', 'Sample IDs'],
    ['input_fastq', 'Input FASTQ'],
    ['reference_fasta', 'Reference FASTA'],
    ['min_mapq', 'Min MAPQ'],
    ['kmer_size', 'K-mer size'],
    ['use_gpu', 'Use GPU'],
    ['ncbi_api_url', 'NCBI API URL'],
    ['pdb_ids', 'PDB IDs'],
    ['min_gc', 'Min GC'],
    ['blast_db', 'BLAST db'],
    ['output_json', 'Output JSON'],
    ['cds_only', 'CDS only'],
    ['n', 'N'],
    ['threads', 'Threads'],
    // camelCase keys, with the capitals of an acronym kept
    ['perGene', 'Per gene'],
    ['showSD', 'Show SD'],
    ['PositionLevel', 'Position level'],
    // a key written in capitals is not an acronym
    ['LEN_READ', 'Len read'],
  ])('%s reads %s', (key, label) => {
    expect(paramLabel(key, {})).toBe(label);
  });

  it('keeps the label the catalogue gives', () => {
    expect(paramLabel('query', { label: 'Query FASTA' })).toBe('Query FASTA');
    expect(paramLabel('qualified_quality_phred', { label: 'qualified_quality_phred' })).toBe('qualified_quality_phred');
  });

  it('falls back to the key when the catalogue label is empty', () => {
    expect(paramLabel('log_level', { label: '  ' })).toBe('Log level');
    expect(paramLabel('log_level')).toBe('Log level');
  });

  it('leaves no snake_case on any parameter of the shipped catalogue that has no label of its own', () => {
    const catalogue = normalizeObjectInfo(rawMetadata);
    const raw: string[] = [];
    for (const meta of Object.values(catalogue)) {
      for (const [key, spec] of Object.entries({ ...meta.input_types?.required, ...meta.input_types?.optional })) {
        const label = paramLabel(key, spec);
        if (!spec.label && label.includes('_')) raw.push(`${meta.id}.${key}: ${label}`);
      }
    }
    expect(raw).toEqual([]);
  });
});
