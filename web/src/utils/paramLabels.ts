// What a parameter or a port is called on the node. The catalogue's own label
// wins; otherwise the key is turned into words ("qualified_quality_phred"
// reads "Qualified quality Phred"), with the terms of the field written the
// way people write them. Option values of a select are values, not labels, and
// are never passed through here. The raw key stays in the canvas tooltip.

// Lower-case word to the way it is written. A plural "s" after a term keeps
// the term's case ("ids" reads "IDs").
const TERMS: Record<string, string> = {
  id: 'ID',
  url: 'URL',
  dna: 'DNA',
  rna: 'RNA',
  bam: 'BAM',
  sam: 'SAM',
  vcf: 'VCF',
  fastq: 'FASTQ',
  fasta: 'FASTA',
  gff: 'GFF',
  gtf: 'GTF',
  bed: 'BED',
  csv: 'CSV',
  tsv: 'TSV',
  json: 'JSON',
  html: 'HTML',
  pdf: 'PDF',
  cpu: 'CPU',
  gpu: 'GPU',
  qc: 'QC',
  pcr: 'PCR',
  orf: 'ORF',
  umi: 'UMI',
  snp: 'SNP',
  cds: 'CDS',
  utr: 'UTR',
  ncbi: 'NCBI',
  blast: 'BLAST',
  kegg: 'KEGG',
  mapq: 'MAPQ',
  phred: 'Phred',
  kmer: 'k-mer',
  'k-mer': 'k-mer',
  pdb: 'PDB',
  sra: 'SRA',
  gc: 'GC',
  hmm: 'HMM',
  msa: 'MSA',
  pca: 'PCA',
  umap: 'UMAP',
  fdr: 'FDR',
  tpm: 'TPM',
  otu: 'OTU',
  asv: 'ASV',
  api: 'API',
  http: 'HTTP',
  ftp: 'FTP',
  // File formats, as data type names show them ("TXT" beside "TSV" and "HTML").
  txt: 'TXT',
  gz: 'GZ',
  tgz: 'TGZ',
  zip: 'ZIP',
  tar: 'TAR',
  xml: 'XML',
  yaml: 'YAML',
  jsonl: 'JSONL',
  xlsx: 'XLSX',
  svg: 'SVG',
  png: 'PNG',
  bai: 'BAI',
  bcf: 'BCF',
  cram: 'CRAM',
  gff3: 'GFF3',
  gfa: 'GFA',
  gbz: 'GBZ',
  gbff: 'GBFF',
  embl: 'EMBL',
  paf: 'PAF',
  maf: 'MAF',
  agp: 'AGP',
  npz: 'NPZ',
  h5ad: 'H5AD',
  biom: 'BIOM',
  sbol: 'SBOL',
  odgi: 'ODGI',
  hal: 'HAL',
  vg: 'VG',
  bigwig: 'bigWig',
  bedgraph: 'bedGraph',
};

function term(word: string): string {
  const known = TERMS[word];
  if (known) return known;
  if (word.length > 2 && word.endsWith('s')) {
    const singular = TERMS[word.slice(0, -1)];
    if (singular) return `${singular}s`;
  }
  return word;
}

/** The key split into words: underscores, spaces and camelCase boundaries. */
function words(key: string): string[] {
  return key
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .replace(/([A-Z]+)([A-Z][a-z])/g, '$1 $2')
    .split(/[_\s]+/)
    .filter(Boolean);
}

/** The label of a parameter or port: the catalogue's label, else its key as words. */
export function paramLabel(key: string, spec?: { label?: unknown } | null): string {
  const given = spec?.label;
  if (typeof given === 'string' && given.trim()) return given;
  const parts = words(key);
  if (parts.length === 0) return key;
  // An all-capital word inside a key that is not all capitals is an acronym
  // its author wrote on purpose ("showSD").
  const shouting = key === key.toUpperCase();
  const text = parts
    .map(part => (!shouting && part.length > 1 && part === part.toUpperCase() && /[A-Z]/.test(part) ? part : term(part.toLowerCase())))
    .join(' ');
  return text.charAt(0).toUpperCase() + text.slice(1);
}
