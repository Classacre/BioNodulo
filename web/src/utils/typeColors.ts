// One colour per data type, shared by the links on the canvas and the ports
// they leave and enter, so a FASTQ link and both of its ends read alike.
// Sequencing reads lean warm, alignment formats blue, variants red,
// quantification purple and scalars desaturated jewel tones; any other type
// gets a stable colour from its name, the same for everyone sharing a workflow.

/** The colour of a port that takes anything (ANY, '*') or has no declared type. */
export const NEUTRAL_TYPE_COLOR = '#94a3b8';

const TYPE_COLORS: Record<string, string> = {
  FASTQ: '#f59e0b', FASTQ_LIST: '#f59e0b', FASTQ_PAIRED: '#f59e0b',
  FASTA: '#8b5cf6', FASTA_LIST: '#8b5cf6', BIOSEQ: '#8b5cf6', BIOSEQ_LIST: '#8b5cf6',
  BAM: '#3b82f6', BAM_INDEXED: '#2563eb', SAM: '#60a5fa', CRAM: '#1d4ed8',
  VCF: '#ef4444', VCF_INDEXED: '#dc2626', BCF: '#f43f5e',
  GFF: '#10b981', GTF: '#10b981', BED: '#22c55e', BEDGRAPH: '#84cc16', BIGWIG: '#65a30d',
  ASSEMBLY: '#22c55e', ASSEMBLY_DIR: '#16a34a',
  PHYLOGENY_TREE: '#14b8a6', NEWICK: '#14b8a6', MSA: '#0d9488',
  INDEX_DIR: '#06b6d4', KRAKEN2_DB: '#0891b2',
  BWA_INDEX: '#06b6d4', HISAT2_INDEX: '#06b6d4', BOWTIE2_INDEX: '#06b6d4',
  KALLISTO_INDEX: '#06b6d4', SALMON_INDEX: '#06b6d4',
  QC_REPORT_DIR: '#ec4899', MULTIQC_REPORT: '#ec4899',
  HTML_REPORT: '#f97316', PDF: '#f97316', PNG: '#fb7185', IMAGE: '#fb7185',
  CSV: '#a855f7', TSV: '#a855f7', COUNT_MATRIX: '#a855f7', SAMPLE_SHEET: '#a855f7',
  DIRECTORY: '#64748b', OUTPUT_DIR: '#475569', FILE: '#94a3b8',
  // STRING ports are on most nodes, so their mid slate keeps a 3:1 contrast on
  // the light and the dark node surface alike; a dark slate vanishes on the latter.
  STRING: '#7a8aa6', INT: '#6366f1', FLOAT: '#f43f5e', BOOLEAN: '#eab308',
};

const FALLBACK_PALETTE = [
  '#94a3b8', '#a78bfa', '#fb923c', '#34d399', '#fbbf24',
  '#f472b6', '#60a5fa', '#a3e635', '#22d3ee', '#fda4af',
];

function hashString(value: string): number {
  let hash = 5381;
  for (let i = 0; i < value.length; i += 1) {
    hash = ((hash << 5) + hash + value.charCodeAt(i)) | 0;
  }
  return Math.abs(hash);
}

/**
 * The colour of a data type. A union ('BAM,SAM' or 'BAM|SAM') takes the
 * colour of its first member; ANY, '*' and an empty type are neutral grey.
 */
export function typeColor(type: string | null | undefined): string {
  const first = String(type ?? '').split(/[|,]/)[0].trim().toUpperCase();
  if (!first || first === 'ANY' || first === '*') return NEUTRAL_TYPE_COLOR;
  return TYPE_COLORS[first] ?? FALLBACK_PALETTE[hashString(first) % FALLBACK_PALETTE.length];
}

/**
 * The dark text on a light colour. Darker than the theme's text: the
 * mid-light violets and indigos of the node categories reach 4.5:1 only with
 * a near-black on them, and white does not reach it there either.
 */
export const DARK_TEXT_ON_COLOR = '#020617';

/** WCAG relative luminance of a `#rrggbb` colour, null for anything else. */
function luminanceOf(color: string): number | null {
  const hex = /^#([0-9a-f]{6})$/i.exec(color)?.[1];
  if (!hex) return null;
  const channel = (offset: number) => {
    const c = parseInt(hex.slice(offset, offset + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(0) + 0.7152 * channel(2) + 0.0722 * channel(4);
}

const DARK_TEXT_LUMINANCE = luminanceOf(DARK_TEXT_ON_COLOR) ?? 0;

/** Dark or white text, whichever has the higher contrast on a `#rrggbb` background. */
export function textColorOn(background: string): string {
  const luminance = luminanceOf(background);
  if (luminance === null) return '#ffffff';
  const onDark = (luminance + 0.05) / (DARK_TEXT_LUMINANCE + 0.05);
  const onWhite = 1.05 / (luminance + 0.05);
  return onDark > onWhite ? DARK_TEXT_ON_COLOR : '#ffffff';
}
