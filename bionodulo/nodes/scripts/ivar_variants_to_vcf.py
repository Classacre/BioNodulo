"""Write an iVar variants table as VCF.

``ivar variants`` only writes its own table. The INFO fields and the FILTER
values are those of the Galaxy iVar Variants wrapper, so a VCF made here reads
like one made there.
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

_INFO = (
    ("DP", "1", "Integer", "Total depth"),
    ("REF_DP", "1", "Integer", "Depth of reference base"),
    ("REF_RV", "1", "Integer", "Depth of reference base on reverse reads"),
    ("REF_QUAL", "1", "Integer", "Mean quality of reference base"),
    ("ALT_DP", "1", "Integer", "Depth of alternate base"),
    ("ALT_RV", "1", "Integer", "Depth of alternate base on reverse reads"),
    ("ALT_QUAL", "1", "Integer", "Mean quality of alternate base"),
    ("AF", "1", "Float", "Frequency of alternate base"),
    ("INDEL", "0", "Flag", "The variant is an insertion or a deletion"),
    ("DP4", "4", "Integer", "Reference forward, reference reverse, alternate forward, alternate reverse depth"),
)


def _header() -> list[str]:
    return [
        "##fileformat=VCFv4.2",
        "##source=iVar",
        *(
            f'##INFO=<ID={key},Number={number},Type={kind},Description="{text}">'
            for key, number, kind, text in _INFO
        ),
        '##FILTER=<ID=PASS,Description="p-value of the iVar test at most 0.05">',
        '##FILTER=<ID=FAIL,Description="p-value of the iVar test above 0.05">',
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO",
    ]


def _alleles(ref: str, alt: str) -> tuple[str, str, bool]:
    """REF and ALT as VCF writes them, and whether the variant is an indel.

    iVar writes an insertion as ``+BASES`` and a deletion as ``-BASES``, both
    after the reference base of the position.
    """
    if alt.startswith("+"):
        return ref, ref + alt[1:], True
    if alt.startswith("-"):
        return ref + alt[1:], ref, True
    return ref, alt, False


def convert(table: Path, vcf: Path, *, pass_only: bool = False) -> None:
    """Write the variants of ``table`` to ``vcf``."""
    lines = _header()
    seen: set[tuple[str, str, str, str]] = set()
    with Path(table).open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE):
            passed = row["PASS"] == "TRUE"
            ref, alt, indel = _alleles(row["REF"], row["ALT"])
            key = (row["REGION"], row["POS"], ref, alt)
            # With annotations iVar writes one line per feature that covers the position.
            if key in seen or (pass_only and not passed):
                continue
            seen.add(key)
            ref_depth, ref_reverse = int(row["REF_DP"]), int(row["REF_RV"])
            alt_depth, alt_reverse = int(row["ALT_DP"]), int(row["ALT_RV"])
            info = [
                f"DP={row['TOTAL_DP']}",
                f"REF_DP={ref_depth}",
                f"REF_RV={ref_reverse}",
                f"REF_QUAL={row['REF_QUAL']}",
                f"ALT_DP={alt_depth}",
                f"ALT_RV={alt_reverse}",
                f"ALT_QUAL={row['ALT_QUAL']}",
                f"AF={row['ALT_FREQ']}",
                *(["INDEL"] if indel else []),
                f"DP4={ref_depth - ref_reverse},{ref_reverse},{alt_depth - alt_reverse},{alt_reverse}",
            ]
            lines.append(
                "\t".join([row["REGION"], row["POS"], ".", ref, alt, ".", "PASS" if passed else "FAIL", ";".join(info)])
            )
    Path(vcf).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Write an iVar variants table as VCF.")
    parser.add_argument("table", type=Path, help="the .tsv file of ivar variants")
    parser.add_argument("vcf", type=Path, help="the VCF file to write")
    parser.add_argument("--pass_only", action="store_true", help="only variants whose PASS column is TRUE")
    args = parser.parse_args()
    convert(args.table, args.vcf, pass_only=args.pass_only)


if __name__ == "__main__":
    main()
