// Loose type compatibility between an output and an input port: the one rule
// the canvas uses to warn about a link and node search uses to filter by type.
// Anything goes if either side is unknown or generic (ANY/*). Otherwise the
// source output type must be in the target input's accepted set (inputs may
// be an `A|B` union) OR share the same type family, so BAM_INDEXED→BAM and
// FASTQ_PAIRED→FASTQ stay valid while cross-family links (FASTQ→VCF) do not.
// Deliberately lenient: better to allow an odd link than to block a real one
// the backend would accept.
export function typesCompatible(outType: string, inType: string): boolean {
  if (!outType || !inType) return true;
  const o = outType.toUpperCase();
  if (o === 'ANY' || o === '*') return true;
  const accepted = inType.toUpperCase().split(/[|,]/).map(s => s.trim()).filter(Boolean);
  if (accepted.some(a => a === 'ANY' || a === '*' || a === o)) return true;
  const oFamily = o.split('_')[0];
  return accepted.some(a => a.split('_')[0] === oFamily);
}
