// The node category table: one row per category id the backend emits in
// NodeMetadata.category. The library's group labels, group order and
// default-open groups, and the canvas header colour of a node, all come from
// here. A category missing from the table still works: it shows its raw id,
// sorts after the known ones and takes a colour from the keyword rules in
// utils/nodeColor.ts.
import type { TFunction } from 'i18next';

export interface NodeCategory {
  /** The id the backend emits. */
  id: string;
  /** Locale key of the display label. */
  labelKey: string;
  /** Position in the node library; lower comes first. */
  order: number;
  /** Header colour of the category's nodes on the canvas (its title is dark or white, whichever reads better: textColorOn). */
  color: string;
  /** Expanded when the node library opens. */
  defaultOpen: boolean;
  /** Older spellings of the same category still found in saved workflows and templates. */
  aliases: readonly string[];
}

type Row = [id: string, labelKey: string, color: string, extra?: { defaultOpen?: boolean; aliases?: string[] }];

// In library order, roughly the order a pipeline is built in.
const ROWS: Row[] = [
  ['input', 'nodeCategories.input', '#0d9488', { defaultOpen: true }],
  ['primitive', 'nodeCategories.primitive', '#475569'],
  ['qc', 'nodeCategories.qualityControl', '#ec4899', { defaultOpen: true, aliases: ['Quality Control'] }],
  ['trimming', 'nodeCategories.readPreprocessing', '#f59e0b', { aliases: ['Read Preprocessing'] }],
  ['long_read', 'nodeCategories.longRead', '#d97706'],
  ['sequence', 'nodeCategories.sequence', '#b45309'],
  ['seqkit', 'nodeCategories.seqkit', '#b45309'],
  ['emboss', 'nodeCategories.emboss', '#a16207'],
  ['unikmer', 'nodeCategories.unikmer', '#a16207'],
  ['alignment', 'nodeCategories.alignment', '#3b82f6'],
  ['samtools', 'nodeCategories.samtools', '#60a5fa', { aliases: ['SAM/BAM Processing'] }],
  ['genomics', 'nodeCategories.genomics', '#2563eb'],
  ['epigenomics', 'nodeCategories.epigenomics', '#1d4ed8'],
  ['chip_seq', 'nodeCategories.chipSeq', '#06b6d4'],
  ['variant', 'nodeCategories.variantCalling', '#ef4444', { aliases: ['Variant Calling'] }],
  ['vcflib', 'nodeCategories.vcflib', '#dc2626'],
  ['population_genetics', 'nodeCategories.populationGenetics', '#b91c1c'],
  ['linkage', 'nodeCategories.linkage', '#b91c1c'],
  ['typing', 'nodeCategories.typing', '#e11d48'],
  ['assembly', 'nodeCategories.assembly', '#22c55e'],
  ['pangenomics', 'nodeCategories.pangenomics', '#16a34a'],
  ['comparative_genomics', 'nodeCategories.comparativeGenomics', '#15803d'],
  ['annotation', 'nodeCategories.annotation', '#a855f7'],
  ['biopython', 'nodeCategories.biopython', '#9333ea'],
  ['secondary_metabolism', 'nodeCategories.secondaryMetabolism', '#7e22ce'],
  ['rna_structure', 'nodeCategories.rnaStructure', '#c026d3'],
  ['rna_seq', 'nodeCategories.rnaSeq', '#f97316'],
  ['single_cell', 'nodeCategories.singleCell', '#d946ef'],
  ['spatial_transcriptomics', 'nodeCategories.spatialTranscriptomics', '#c026d3'],
  ['proteomics', 'nodeCategories.proteomics', '#ea580c'],
  ['metabolomics', 'nodeCategories.metabolomics', '#c2410c'],
  ['metagenomics', 'nodeCategories.metagenomics', '#8b5cf6'],
  ['taxonomy', 'nodeCategories.taxonomy', '#7c3aed'],
  ['taxonkit', 'nodeCategories.taxonkit', '#7c3aed'],
  ['phylogeny', 'nodeCategories.phylogenetics', '#14b8a6', { aliases: ['Phylogenetics'] }],
  ['clustering', 'nodeCategories.clustering', '#0f766e'],
  ['crispr', 'nodeCategories.crispr', '#db2777'],
  ['codon_design', 'nodeCategories.codonDesign', '#be185d'],
  ['synthetic_biology', 'nodeCategories.syntheticBiology', '#be185d'],
  ['ml_design', 'nodeCategories.mlDesign', '#9d174d'],
  ['ai', 'nodeCategories.ai', '#4f46e5'],
  ['simulation', 'nodeCategories.simulation', '#4f46e5'],
  ['statistics', 'nodeCategories.statistics', '#0e7490'],
  ['visualization', 'nodeCategories.visualization', '#0891b2'],
  ['reporting', 'nodeCategories.reporting', '#155e75'],
  ['r', 'nodeCategories.r', '#0369a1'],
  ['data_transform', 'nodeCategories.dataTransform', '#0e7490'],
  ['csvtk', 'nodeCategories.csvtk', '#0e7490'],
  ['databases', 'nodeCategories.databases', '#0369a1'],
  ['metadata', 'nodeCategories.metadata', '#57534e'],
  ['api', 'nodeCategories.api', '#4338ca'],
  ['hpc', 'nodeCategories.hpc', '#6366f1'],
  ['storage', 'nodeCategories.storage', '#52525b'],
  ['workflow', 'nodeCategories.workflow', '#52525b'],
  ['flow_control', 'nodeCategories.flowControl', '#57534e'],
  ['conversion', 'nodeCategories.conversion', '#78716c'],
  ['validation', 'nodeCategories.validation', '#475569'],
  ['utils', 'nodeCategories.utility', '#64748b', { aliases: ['Utility'] }],
  ['utils/format', 'nodeCategories.utilsFormat', '#64748b'],
  ['utils/dev', 'nodeCategories.utilsDev', '#64748b'],
];

export const NODE_CATEGORIES: readonly NodeCategory[] = ROWS.map(([id, labelKey, color, extra], order) => ({
  id, labelKey, order, color, defaultOpen: extra?.defaultOpen ?? false, aliases: extra?.aliases ?? [],
}));

// Spelling differences (case, spaces, hyphens) do not make a new category:
// "RNA-Seq" and "rna_seq" are the same.
function lookupKey(category: string): string {
  return category.trim().toLowerCase().replace(/[^a-z0-9/]+/g, '_').replace(/^_+|_+$/g, '');
}

const BY_KEY = new Map<string, NodeCategory>();
for (const category of NODE_CATEGORIES) {
  for (const name of [category.id, ...category.aliases]) BY_KEY.set(lookupKey(name), category);
}

export function findNodeCategory(category: string | undefined): NodeCategory | undefined {
  return category ? BY_KEY.get(lookupKey(category)) : undefined;
}

/** The category a node is grouped under: the table id, else the raw value, else 'Other'. */
export function canonicalNodeCategory(category: string | undefined): string {
  if (!category) return 'Other';
  return findNodeCategory(category)?.id ?? category;
}

/** Library order of two categories: table order, then unknown ones by name, then 'Other'. */
export function compareNodeCategories(a: string, b: string): number {
  const rank = (category: string) => category === 'Other' ? Number.MAX_SAFE_INTEGER : findNodeCategory(category)?.order ?? NODE_CATEGORIES.length;
  return rank(a) - rank(b) || a.localeCompare(b);
}

export const DEFAULT_OPEN_NODE_CATEGORIES: ReadonlySet<string> = new Set(
  NODE_CATEGORIES.filter(category => category.defaultOpen).map(category => category.id),
);

export function nodeCategoryDisplayLabel(category: string | undefined, t: TFunction, otherLabel: string): string {
  if (!category || category === 'Other') return otherLabel;
  const known = findNodeCategory(category);
  return known ? t(known.labelKey) : category;
}
