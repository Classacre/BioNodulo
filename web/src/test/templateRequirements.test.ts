import { readFileSync, readdirSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import i18n from '../i18n';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import { templateNeeds, templateNeedsLabel, templateTagLabel } from '../features/templates/templateRequirements';
import type { NodeMetadata, ObjectInfo } from '../types';

function node(id: string, tools: string[] = [], display = id): NodeMetadata {
  return { id, display_name: display, category: 'test', requires_external_tools: tools };
}

const catalog: ObjectInfo = {
  string_primitive: node('string_primitive'),
  string_operations: node('string_operations'),
  fastp: node('fastp', ['fastp']),
  fastqc: node('fastqc', ['fastqc']),
  multiqc: node('multiqc', ['multiqc']),
  multiqc_again: node('multiqc_again', ['multiqc']),
  bwa: node('bwa', ['bwa', 'samtools']),
  bp_blast: node('bp_blast', [], 'BLAST Search'),
};

describe('what a template needs', () => {
  it('needs nothing when every node is built in', () => {
    const needs = templateNeeds({ tools: ['string_primitive', 'string_operations'] }, catalog);
    expect(needs).toEqual({ tools: [], builtinOnly: true });
    expect(templateNeedsLabel(needs, i18n.t)).toBe('Built-in nodes only');
  });

  it('lists each tool once, in the order the nodes are met', () => {
    const needs = templateNeeds({ tools: ['fastp', 'string_primitive', 'multiqc', 'multiqc_again', 'fastqc'] }, catalog);
    expect(needs).toEqual({ tools: ['fastp', 'multiqc', 'fastqc'], builtinOnly: false });
    expect(templateNeedsLabel(needs, i18n.t)).toBe('Needs fastp, multiqc, fastqc');
  });

  it('names three tools and counts the rest', () => {
    const needs = templateNeeds({ tools: ['fastp', 'fastqc', 'multiqc', 'bwa'] }, catalog);
    expect(needs.tools).toEqual(['fastp', 'fastqc', 'multiqc', 'bwa', 'samtools']);
    expect(templateNeedsLabel(needs, i18n.t)).toBe('Needs fastp, fastqc, multiqc +2');
  });

  it('names a node type the catalogue does not have, and nothing for the ones the editor draws', () => {
    expect(templateNeeds({ tools: ['subgraph', 'note', 'group', 'string_primitive'] }, catalog))
      .toEqual({ tools: [], builtinOnly: true });
    expect(templateNeeds({ tools: ['string_primitive', 'salmon', 'constructor', 'fastqc'] }, catalog))
      .toEqual({ tools: ['salmon', 'constructor', 'fastqc'], builtinOnly: false });
  });

  it('reads a node-id tag as the node name and other tags with spaces', () => {
    expect(templateTagLabel('bp_blast', catalog)).toBe('BLAST Search');
    expect(templateTagLabel('guide_rna', catalog)).toBe('guide rna');
    expect(templateTagLabel('constructor', catalog)).toBe('constructor');
  });

  it('says what each shipped template needs from the shipped catalogue', () => {
    const shipped = normalizeObjectInfo(rawMetadata);
    const templatesDir = resolve(process.cwd(), '..', 'templates');
    const lines = new Map<string, string>();
    for (const file of readdirSync(templatesDir).filter(name => name.endsWith('.json'))) {
      const workflow = JSON.parse(readFileSync(resolve(templatesDir, file), 'utf8')) as {
        tools?: string[]; nodes: Array<{ type: string }>;
      };
      // The host lists a template's tools, or its node types when it names none.
      const tools = workflow.tools ?? workflow.nodes.map(item => item.type);
      lines.set(file, templateNeedsLabel(templateNeeds({ tools }, shipped), i18n.t));
    }
    expect(lines.get('fastq_qc_pipeline.json')).toMatch(/^Needs /);
    expect(lines.get('protein_structure_database_workflow.json')).toBe('Built-in nodes only');
    for (const line of lines.values()) expect(line).toMatch(/^(Built-in nodes only|Needs \S.*)$/);
  });
});
