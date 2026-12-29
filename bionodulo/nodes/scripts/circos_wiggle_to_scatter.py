#!/usr/bin/env python
"""Write the intervals of a bigWig file as a Circos 2D track.

The Galaxy wrapper's scatter-from-wiggle.py, with one change: a sequence that
the file lists without any data is skipped.

    circos_wiggle_to_scatter.py BIGWIG
"""

import sys


def main(path):
    import pyBigWig

    handle = pyBigWig.open(path)
    for chrom in sorted(handle.chroms()):
        for start, end, value in handle.intervals(chrom) or ():
            sys.stdout.write(f"{chrom}\t{start}\t{end}\t{value}\n")


if __name__ == "__main__":
    main(sys.argv[1])
