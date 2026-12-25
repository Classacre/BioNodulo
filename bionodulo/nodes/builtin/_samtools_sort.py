"""How many threads a step gives ``samtools sort``."""

from __future__ import annotations

from typing import Any

# samtools sort takes its memory per thread (-m, 768 MiB without it), and the
# engine raises a step's threads to the cores of the machine. Without a limit
# the memory would grow with the machine, to 96 GiB on 128 cores.
MOST_SORT_THREADS = 16


def sort_threads(threads: Any) -> str:
    """The value of ``samtools sort -@`` for a step that runs with *threads* threads."""
    return str(min(int(threads), MOST_SORT_THREADS))
