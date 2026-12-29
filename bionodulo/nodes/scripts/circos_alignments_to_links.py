#!/usr/bin/env python
"""Write one Circos link for every pair of rows in each alignment block.

The Galaxy wrapper's alignments-to-links.py, with one change: a MAF row on the
minus strand counts its start from the start of the reverse-complemented
sequence, so it is turned into a position on the forward strand.

    circos_alignments_to_links.py ALIGNMENT maf|xmfa|stockholm
"""

import itertools
import sys

FORMATS = {"xmfa": "mauve", "maf": "maf", "nex": "nexus", "stockholm": "stockholm"}


def span(record):
    """Start and end of a row on the forward strand."""
    notes = record.annotations
    start = notes["start"]
    if "size" not in notes:
        return start, notes["end"]
    size = notes["size"]
    if notes.get("strand") == -1:
        start = notes["srcSize"] - start - size
    return start, start + size


def main(path, extension):
    from Bio import AlignIO

    for block in AlignIO.parse(path, FORMATS.get(extension, "maf")):
        for first, second in itertools.combinations(block, 2):
            first_start, first_end = span(first)
            second_start, second_end = span(second)
            sys.stdout.write(
                f"{first.id}\t{first_start}\t{first_end}\t{second.id}\t{second_start}\t{second_end}\n"
            )


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
