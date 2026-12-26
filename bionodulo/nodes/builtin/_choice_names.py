"""What the codes mean that steps of several families offer as a choice.

The names are for ``option_labels`` of an input, by the stored value as text;
the sentences are for its description.
"""

from __future__ import annotations

from collections.abc import Iterable

# https://www.ncbi.nlm.nih.gov/Taxonomy/Utils/wprintgc.cgi
GENETIC_CODES = {
    "1": "Standard",
    "2": "Vertebrate mitochondrial",
    "3": "Yeast mitochondrial",
    "4": "Mycoplasma, Spiroplasma; mold, protozoan and coelenterate mitochondrial",
    "5": "Invertebrate mitochondrial",
    "6": "Ciliate, dasycladacean and Hexamita nuclear",
    "9": "Echinoderm and flatworm mitochondrial",
    "10": "Euplotid nuclear",
    "11": "Bacterial, archaeal and plant plastid",
    "12": "Alternative yeast nuclear",
    "13": "Ascidian mitochondrial",
    "14": "Alternative flatworm mitochondrial",
    "15": "Blepharisma nuclear",
    "16": "Chlorophycean mitochondrial",
    "21": "Trematode mitochondrial",
    "22": "Scenedesmus obliquus mitochondrial",
    "23": "Thraustochytrium mitochondrial",
    "24": "Rhabdopleuridae mitochondrial",
    "25": "Candidate division SR1 and Gracilibacteria",
    "26": "Pachysolen tannophilus nuclear",
    "27": "Karyorelict nuclear",
    "28": "Condylostoma nuclear",
    "29": "Mesodinium nuclear",
    "30": "Peritrich nuclear",
    "31": "Blastocrithidia nuclear",
    "33": "Cephalodiscidae mitochondrial",
}
WHICH_GENETIC_CODE = (
    "NCBI Taxonomy names the code of every organism, and that of its mitochondria; "
    "a wrong one gives wrong proteins without an error"
)

# https://ccb.jhu.edu/software/FLASH/MANUAL; Illumina changed from 64 to 33 with version 1.8.
QUALITY_ENCODINGS = {
    "33": "Phred+33: Sanger, Illumina 1.8 and later",
    "64": "Phred+64: Illumina 1.3 to 1.7",
}
WHICH_QUALITY_ENCODING = "FastQC names the encoding of a file; a wrong one shifts every quality value"
QUALITY_BASE = (
    "What the quality letters count from: 33 for Sanger and Illumina 1.8 and later, 64 for Illumina 1.3 to 1.7. "
    f"{WHICH_QUALITY_ENCODING}"
)

# The rules as RSeQC 5.0.3 prints them; forward means that read 1 lies on the strand of its gene.
WHICH_STRAND = (
    "The kit decides it: kits that use dUTP are reversely stranded. RSeQC Infer Experiment finds it from the "
    "alignment: most reads 1++,1--,2+-,2-+ (or ++,--) is forward, most reads 1+-,1-+,2++,2-- (or +-,-+) is reverse, "
    "and half of each is unstranded"
)

READING_FRAMES = {
    "1": "Forward 1",
    "2": "Forward 2",
    "3": "Forward 3",
    "-1": "Reverse 1",
    "-2": "Reverse 2",
    "-3": "Reverse 3",
    "6": "All six frames",
}

# bcftools 1.24, doc/bcftools.txt, --regions-overlap.
REGION_OVERLAPS = {
    "0": "Records that start inside",
    "1": "Also records that reach inside",
    "2": "Only records whose change reaches inside",
}
WHICH_OVERLAP = (
    "It matters for deletions and other long records at the edge. Take 0 when neighbouring regions are worked on "
    "apart and joined again, so that no record comes twice"
)


def genetic_codes(numbers: Iterable[str], **more: str) -> dict[str, str]:
    """The names of the genetic codes a tool offers."""
    return {**{number: GENETIC_CODES[number] for number in numbers if number}, **more}
