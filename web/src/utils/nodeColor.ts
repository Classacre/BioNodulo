// The colour a node is drawn in, on the canvas and in workflow thumbnails.
import type { NodeMetadata } from '../types';
import { NODE_CATEGORIES, findNodeCategory } from './nodeCategories';

const FALLBACK_COLOR = '#64748b';

/** The colour of a frame (a group node) that has none of its own. */
export const GROUP_DEFAULT_COLOR = '#6366f1';

/** The size of a frame that has none of its own. */
export const GROUP_DEFAULT_SIZE = { width: 320, height: 200 } as const;

// Categories the node table does not know (registry-generated nodes, nodes
// saved by older versions) get a colour from a substring search on category +
// id + display name before falling back to slate gray. Order matters: first
// match wins, so put more specific keywords earlier.
const COLOR_KEYWORD_RULES: Array<[string, string]> = [
  ['input', '#0d9488'],
  ['qc', '#ec4899'],
  ['quality', '#ec4899'],
  ['preprocess', '#f59e0b'],
  ['trim', '#f59e0b'],
  ['cutadapt', '#f59e0b'],
  ['fastp', '#f59e0b'],
  ['samtools', '#60a5fa'],
  ['sam/bam', '#60a5fa'],
  ['align', '#3b82f6'],
  ['hisat', '#3b82f6'],
  ['bowtie', '#3b82f6'],
  ['bwa', '#3b82f6'],
  ['minimap', '#3b82f6'],
  ['star', '#3b82f6'],
  ['variant', '#ef4444'],
  ['gatk', '#ef4444'],
  ['bcftools', '#ef4444'],
  ['freebayes', '#ef4444'],
  ['vcftools', '#ef4444'],
  ['assembly', '#22c55e'],
  ['spades', '#22c55e'],
  ['canu', '#22c55e'],
  ['flye', '#22c55e'],
  ['unicycler', '#22c55e'],
  ['megahit', '#22c55e'],
  ['quast', '#22c55e'],
  ['annotation', '#a855f7'],
  ['prokka', '#a855f7'],
  ['bakta', '#a855f7'],
  ['eggnog', '#a855f7'],
  ['phylo', '#14b8a6'],
  ['mafft', '#14b8a6'],
  ['iqtree', '#14b8a6'],
  ['fasttree', '#14b8a6'],
  ['raxml', '#14b8a6'],
  ['clustalo', '#14b8a6'],
  ['single', '#d946ef'],
  ['cellranger', '#d946ef'],
  ['metag', '#8b5cf6'],
  ['kraken', '#8b5cf6'],
  ['bracken', '#8b5cf6'],
  ['metaphlan', '#8b5cf6'],
  ['humann', '#8b5cf6'],
  ['checkm', '#8b5cf6'],
  ['maxbin', '#8b5cf6'],
  ['quantif', '#a855f7'],
  ['count', '#a855f7'],
  ['featurecounts', '#a855f7'],
  ['kallisto', '#a855f7'],
  ['salmon', '#a855f7'],
  ['stringtie', '#a855f7'],
  ['differential', '#ef4444'],
  ['deseq', '#ef4444'],
  ['expression', '#a855f7'],
  ['peak', '#06b6d4'],
  ['macs', '#06b6d4'],
  ['chip', '#06b6d4'],
  ['deeptools', '#3b82f6'],
  ['bedtools', '#60a5fa'],
  ['hpc', '#6366f1'],
  ['biopython', '#a855f7'],
  ['biostrings', '#a855f7'],
  ['blast', '#a855f7'],
  ['plot', '#ec4899'],
  ['heatmap', '#ec4899'],
  ['viz', '#ec4899'],
  ['note', '#f59e0b'],
];

/** Every colour nodeColor can give a node: the category table's, the keyword rules' and the fallback. */
export const DEFAULT_NODE_COLORS: readonly string[] = [...new Set([
  ...NODE_CATEGORIES.map(category => category.color), ...COLOR_KEYWORD_RULES.map(([, color]) => color), FALLBACK_COLOR,
])];

/**
 * A node's default colour (a colour the user picked is stored in `ui.color`
 * and wins). Callers without the catalogue, such as the thumbnail of a saved
 * workflow, can pass just the node type as `id`.
 */
export function nodeColor(meta: Partial<Pick<NodeMetadata, 'id' | 'category' | 'display_name'>> | null): string {
  if (!meta) return FALLBACK_COLOR;
  const category = meta.category || '';
  const known = findNodeCategory(category);
  if (known) return known.color;
  const haystack = `${category} ${meta.id || ''} ${meta.display_name || ''}`.toLowerCase();
  for (const [keyword, color] of COLOR_KEYWORD_RULES) {
    if (haystack.includes(keyword)) return color;
  }
  return FALLBACK_COLOR;
}
