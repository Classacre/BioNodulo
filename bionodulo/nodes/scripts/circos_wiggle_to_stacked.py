#!/usr/bin/env python
"""Write several bigWig files with the same intervals as a stacked Circos histogram.

The Galaxy wrapper's stack-histogram.py, with one change: a sequence that the
files list without any data is skipped. Where only some of the files have data
there, the run stops, as the values could not be stacked.

    circos_wiggle_to_stacked.py BIGWIG [BIGWIG ...]
"""

import sys


def main(paths):
    import pyBigWig

    handles = [pyBigWig.open(path) for path in paths]
    for chrom in handles[0].chroms():
        tracks = [handle.intervals(chrom) or () for handle in handles]
        if not any(tracks):
            continue
        if not all(tracks):
            empty = ", ".join(path for path, track in zip(paths, tracks) if not track)
            sys.exit(f"{chrom} has data in some of the bigWig files but none in: {empty}")
        for intervals in zip(*tracks):
            start, end = intervals[0][0:2]
            values = ",".join(str(interval[2]) for interval in intervals)
            sys.stdout.write(f"{chrom}\t{start}\t{end}\t{values}\n")


if __name__ == "__main__":
    main(sys.argv[1:])
