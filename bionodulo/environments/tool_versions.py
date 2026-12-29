"""The version of its tool each node was written for, and the environment that holds it.

A tool node is written and checked against one release of its tool. Where the
version the node names is not the one the whole app shares
(``PACKAGE_MIN_VERSIONS`` in ``constants``), the node runs in a named Pixi
environment of its own inside the same workflow bundle, so two nodes of one
workflow can use two releases of the same tool. So does a node whose tool has
the shared version but cannot be installed beside samtools and bcftools, which
stand in the common environment of nearly every workflow, or beside QUAST.

Five tables say it, and nothing else:

``TOOL_ENVIRONMENT_VERSIONS``
    What one such environment pins. The first package of an entry is the
    tool the environment exists for; the rest are helpers it needs in a
    version of their own, each with the reason above it. A helper that is not
    named here keeps the app's one version.

``TOOLS_APART_FROM_SAMTOOLS``
    The part of that table for the tools that cannot stand beside samtools
    and bcftools. ``scripts/check_node_environments.py`` asks the solver, and
    a test holds this list to its answers.

``TOOLS_APART_FROM_QUAST``
    The part of it for a tool that stands beside those two but not beside
    QUAST.

``TOOL_ENVIRONMENTS``
    Which environment a tool belongs to, derived from the first package of
    every entry. A node joins it only when it names exactly that version.

``ENVIRONMENT_EXTRA_PACKAGES``
    Packages an environment's nodes do not name but that have to be in it, so
    that a version reaches the solver. ``python`` alone, without an entry in
    the versions, keeps a Python tool on the app's interpreter instead of the
    newest one the solver would otherwise pick for it.

R is a special case: an environment fixes ``r-base`` to the release its main
package was built for and leaves the other R packages free, because an R
package built for another release never installs beside a fixed ``r-base``.

This module holds data only. ``constants`` imports it, so nothing here may
import from ``constants``.
"""
from __future__ import annotations

# Tools in the version the app shares that the solver refuses beside samtools
# and bcftools. bcftools 1.24 needs zlib 1.3.2; all but three of these, or the
# perl or Python they run on, are built for an older one. Cactus, canu and
# OpenMS need other releases of further libraries the two bring.
TOOLS_APART_FROM_SAMTOOLS: dict[str, dict[str, str]] = {
    "bakta": {"bakta": "==1.9.4"},
    "berokka": {"berokka": "==0.2.3"},
    "bigscape": {"bigscape": "==1.1.9"},
    "breseq": {"breseq": "==0.35.5"},
    "cactus": {"cactus": "==2.9.9"},
    "canu": {"canu": "==2.3"},
    "centrifuge": {"centrifuge": "==1.0.4_beta"},
    "comebin": {"comebin": "==1.0.4"},
    "eggnog-mapper": {"eggnog-mapper": "==2.1.14"},
    "ensembl-vep": {"ensembl-vep": "==113.4"},
    "export2graphlan": {"export2graphlan": "==0.20"},
    "fargene": {"fargene": "==0.1"},
    "graphlan": {"graphlan": "==1.1.3"},
    "mlst": {"mlst": "==2.22.0"},
    "openms": {"openms": "==3.5.0"},
    "panaroo": {"panaroo": "==1.5.0"},
    "perl-bioperl": {"perl-bioperl": "==1.7.8"},
    "preseq": {"preseq": "==3.2.0"},
    "prokka": {"prokka": "==1.15.6"},
    "seqsero2": {"seqsero2": "==1.3.2"},
    "ucsc-bedgraphtobigwig": {"ucsc-bedgraphtobigwig": "==455"},
}

# Tools in the version the app shares that the solver refuses beside QUAST.
# QUAST 5.3.0 needs BLAST 2.16, and a person who assembles a genome uses both.
TOOLS_APART_FROM_QUAST: dict[str, dict[str, str]] = {
    "blast": {"blast": "==2.17.0"},
}

# Environment -> the versions it pins, the tool first. Exact versions are
# written with "==": pixi warns that a bare "9.5" "will result in an error" in
# a future release. The bare ones in PACKAGE_MIN_VERSIONS stay as they are --
# their text is part of the environment ids the committed template locks were
# made from.
TOOL_ENVIRONMENT_VERSIONS: dict[str, dict[str, str]] = {
    **TOOLS_APART_FROM_SAMTOOLS,
    **TOOLS_APART_FROM_QUAST,
    "abricate": {"abricate": "==1.4.0"},
    "abritamr": {"abritamr": "==1.3.0"},
    "adapterremoval": {"adapterremoval": "==2.3.4"},
    "aegean": {"aegean": "==0.16.0"},
    "aldex2": {"bioconductor-aldex2": "==1.26.0", "r-base": "4.1.*"},
    "allegro": {"allegro": "==3"},
    "alphagenome": {"alphagenome": "==0.6.1", "cyvcf2": "==0.31.4"},
    "amas": {"amas": "==1.0"},
    "amplican": {"bioconductor-amplican": "==1.14.0", "r-base": "4.1.*"},
    # r-readr is free: ampvis2 2.8.11 only reads a file with it, and the builds that fit r-base 4.4 differ.
    "ampvis2": {"r-ampvis2": "==2.8.11", "r-base": "4.4.*", "r-readr": "*"},
    "amrfinderplus": {"ncbi-amrfinderplus": "==4.2.7"},
    "ancombc": {"bioconductor-ancombc": "==1.4.0", "r-base": "4.1.*"},
    "angsd": {"angsd": "==0.940"},
    "anndata": {"anndata": "==0.11.4", "scanpy": "==1.11.5"},
    # arriba calls samtools itself; which release fits is decided by arriba's own build.
    "arriba": {"arriba": "==2.5.1", "samtools": "*"},
    "art": {"art": "==2016.06.05"},
    # clair3 2.0.1, which ARTIC's minion step calls, has no build above Python 3.11.
    "artic": {"artic": "==1.7.3", "clair3": "==2.0.1", "python": "3.11.*"},
    "assembly-stats": {"rjchallis-assembly-stats": "==17.02"},
    "astral": {"astral-tree": "==5.7.8"},
    "augustus": {"augustus": "==3.5.0", "maker": "==3.01.03"},
    # barcode_splitter 0.18.4 opens its output in a mode Python 3.11 refuses.
    "barcode-splitter": {"barcode_splitter": "==0.18.4", "python": "3.10.*"},
    # baredsc 1.1.3 calls anndata.read and matplotlib's get_cmap, both dropped later.
    "baredsc": {"baredsc": "==1.1.3", "anndata": "<0.12", "matplotlib": "3.10.*"},
    "barrnap": {"barrnap": "==0.9"},
    "bbmap": {"bbmap": "==39.08"},
    # bctools 0.2.2 imports Bio.Alphabet, which Biopython dropped after 1.77;
    # that release has no build above Python 3.8.
    "bctools": {"bctools": "==0.2.2", "biopython": "==1.77", "python": "3.8.*"},
    "beacon2": {"beacon2-import": "==2.2.4"},
    "biapy": {"biapy": "==3.6.8"},
    "biom-format": {"biom-format": "==2.1.17"},
    "bionet": {"bioconductor-bionet": "==1.34.0", "r-base": "3.3.*"},
    # The script of this node loads BCBio, which imports Bio.Seq.UnknownSeq.
    # Biopython 1.81 dropped it; 1.80 has no build above Python 3.11.
    "blastxml": {"bcbiogff": "==0.6.4", "biopython": "==1.80", "python": "3.11.*"},
    "bmtagger": {"bmtagger": "==3.101"},
    "busco": {"busco": "==5.8.0"},
    "bwameth": {"bwameth": "==0.2.9"},
    "cawlign": {"cawlign": "==0.1.15"},
    "checkm2": {"checkm2": "==1.1.0"},
    # CheRRI 0.7 calls modules that biofilm renamed after 0.0.113.
    "cherri": {"cherri": "==0.7", "biofilm": "<=0.0.113"},
    "chewbbaca": {"chewbbaca": "==3.3.10"},
    "chira": {"chira": "==1.4.3"},
    # chopin2 1.0.9 uses np.Inf, which NumPy 2 removed.
    "chopin2": {"chopin2": "==1.0.9.post1", "numpy": "<2"},
    "chopper-0-13": {"chopper": "==0.13.0"},
    "chromap": {"chromap": "==0.3.2"},
    # CIAlign 1.1.4 calls np.in1d, which NumPy 2.4 removed.
    "cialign": {"cialign": "==1.1.4", "numpy": "<2.4"},
    "circexplorer2": {"circexplorer2": "==2.3.8"},
    "clair3": {"clair3": "==2.0.1"},
    "cnvnator": {"cnvnator": "==0.4.1"},
    "control-freec": {"control-freec": "==11.6"},
    "crossmap": {"crossmap": "==0.7.3"},
    "das-tool": {"das_tool": "==1.1.7"},
    # setuptools 81 dropped pkg_resources, which EukRep imports. With the app's
    # 80.10.2 the solver takes an older build of EukRep on Python 3.13, because
    # the newest build and its scikit-learn stand on Python 3.6.
    "eukrep": {"eukrep": "==0.6.7", "setuptools": "<81"},
    # The script that makes GFF3 of Exonerate's result loads BCBio, as in "blastxml".
    "exonerate": {"exonerate": "==2.4.0", "biopython": "==1.80", "python": "3.11.*"},
    # bx-python 0.7.1 has no build above Python 2.7.
    "extract-genomic-dna": {"bx-python": "==0.7.1", "python": "2.7.*"},
    "fastani": {"fastani": "==1.3"},
    "fasttree": {"fasttree": "==2.1.11"},
    "filtlong": {"filtlong": "==0.3.1"},
    "flash": {"flash": "==1.2.11"},
    "fraggenescan": {"fraggenescan": "==1.30"},
    "gamma": {"gamma": "==2.2"},
    "genomescope2": {"genomescope2": "==2.1.0"},
    "gffcompare": {"gffcompare": "==0.12.10"},
    "gffread": {"gffread": "==0.12.7"},
    "gridss": {"gridss": "==2.13.2"},
    "gtftobed12": {"ucsc-gtftogenepred": "==482", "ucsc-genepredtobed": "==482"},
    "heinz": {"heinz": "==2.0"},
    "htseq": {"htseq": "==2.1.2"},
    # HybPiper imports Bio.Align.Applications when it starts; Biopython 1.86 dropped it.
    "hybpiper": {"hybpiper": "==2.1.6", "biopython": "<1.86"},
    "hyphy": {"hyphy": "==2.5.96"},
    # Kleborate imports pkg_resources, which setuptools 81 dropped. It needs
    # Biopython below 1.78, which ends at Python 3.8, and the app's setuptools
    # 80.10.2 needs a newer Python.
    "kleborate": {"kleborate": "==2.3.2", "kaptive": "==2.0.6", "setuptools": "<81"},
    "krakentools": {"krakentools": "==1.2.1"},
    "krona-2-7": {"krona": "==2.7.1"},
    "magicblast": {"magicblast": "==1.7.0"},
    "mash": {"mash": "==2.3"},
    "mashmap": {"mashmap": "==3.1.3"},
    "megahit-1-1": {"megahit": "==1.1.3"},
    "minia": {"minia": "==3.2.6"},
    "miniasm": {"miniasm": "==0.3_r179"},
    "modeltest-ng": {"modeltest-ng": "==0.1.7"},
    "nonpareil": {"nonpareil": "==3.5.5"},
    # Panaroo imports Bio.Align.Applications when it starts; Biopython 1.86 dropped it.
    "panaroo": {**TOOLS_APART_FROM_SAMTOOLS["panaroo"], "biopython": "<1.86"},
    "pbsv": {"pbsv": "==2.10.0"},
    "pear": {"pear": "==0.9.6"},
    "phyml": {"phyml": "==3.3.20220408"},
    "plasclass": {"plasclass": "==0.1.1"},
    "plasflow": {"plasflow": "==1.1.0"},
    "platypus": {"platypus-variant": "==0.8.1"},
    "prinseq": {"prinseq": "==0.20.4"},
    "prodigal": {"prodigal": "==2.6.3"},
    "py-graphviz": {"graphviz": "==2.42.3", "py-graphviz": "==0.4.10"},
    "qqman": {"r-qqman": "==0.1.4", "r-base": "4.0.*"},
    "quicktree": {"quicktree": "==2.5"},
    "rapidnj": {"rapidnj": "==v2.3.2"},
    "raven": {"raven-assembler": "==1.8.3"},
    "raxml": {"raxml": "==8.2.12"},
    "raxml-ng": {"raxml-ng": "==1.2.2"},
    "recentrifuge": {"recentrifuge": "==1.16.1"},
    "red": {"red": "==2018.09.10"},
    "roary": {"roary": "==3.13.0"},
    "rtg-tools": {"rtg-tools": "==3.12.1"},
    "seqfu": {"seqfu": "==1.28.0"},
    "shovill": {"shovill": "==1.4.2"},
    "smoove": {"smoove": "==0.2.8"},
    "sniffles": {"sniffles": "==2.5.3"},
    "snippy": {"snippy": "==4.6.0"},
    "staramr": {"staramr": "==0.12.3", "mlst": "==2.33.1"},
    "strelka": {"strelka": "==2.9.10"},
    "survivor": {"survivor": "==1.0.7"},
    "svim": {"svim": "==2.0.0"},
    "taxpasta": {"taxpasta": "==0.7.0"},
    # tracy links against htslib itself; its own build decides which release fits.
    "tracy": {"tracy": "==0.7.8", "htslib": "*"},
    "trimns-vgp": {"trimns_vgp": "==1.0"},
    "ucsc-axtchain": {"ucsc-axtchain": "==482"},
    "ucsc-axttomaf": {"ucsc-axttomaf": "==482"},
    "ucsc-chainantirepeat": {"ucsc-chainantirepeat": "==482"},
    "ucsc-chainnet": {"ucsc-chainnet": "==482"},
    "ucsc-chainprenet": {"ucsc-chainprenet": "==482"},
    "ucsc-chainsort": {"ucsc-chainsort": "==482"},
    "ucsc-chainswap": {"ucsc-chainswap": "==482"},
    "ucsc-fasplit": {"ucsc-fasplit": "==482"},
    "ucsc-fatovcf": {"ucsc-fatovcf": "==482"},
    "ucsc-mafaddirows": {"ucsc-mafaddirows": "==482"},
    "ucsc-mafcoverage": {"ucsc-mafcoverage": "==482"},
    "ucsc-maffetch": {"ucsc-maffetch": "==482"},
    "ucsc-maffilter": {"ucsc-maffilter": "==482"},
    "ucsc-maffrag": {"ucsc-maffrag": "==482"},
    "ucsc-maffrags": {"ucsc-maffrags": "==482"},
    "ucsc-mafgene": {"ucsc-mafgene": "==490"},
    "ucsc-maftoaxt": {"ucsc-maftoaxt": "==482"},
    "ucsc-netchainsubset": {"ucsc-netchainsubset": "==482"},
    "ucsc-netfilter": {"ucsc-netfilter": "==482"},
    "ucsc-netsyntenic": {"ucsc-netsyntenic": "==482"},
    "ucsc-nettoaxt": {"ucsc-nettoaxt": "==482"},
    "ucsc-twobittofa": {"ucsc-twobittofa": "==482"},
    "ucsc-wigtobigwig": {"ucsc-wigtobigwig": "==482"},
    "vcflib": {"vcflib": "==1.0.15"},
    "vcftools": {"vcftools": "==0.1.17"},
    "vsearch": {"vsearch": "==2.8.3"},
}

# Tool -> the environment that pins it. The first package of each entry is the
# tool it exists for.
TOOL_ENVIRONMENTS: dict[str, str] = {
    next(iter(versions)): environment
    for environment, versions in TOOL_ENVIRONMENT_VERSIONS.items()
}
# circos and circos-tools are pinned by an environment the circos nodes name
# themselves, so it has no entry of its own above.
TOOL_ENVIRONMENTS["circos"] = "circos"
TOOL_ENVIRONMENTS["circos-tools"] = "circos"

# Environment -> packages its nodes do not name but need in a certain version.
# Every entry comes from a finding about the tool, recorded above the
# environment's versions or, for a plain "python", below.
ENVIRONMENT_EXTRA_PACKAGES: dict[str, tuple[str, ...]] = {
    "barcode-splitter": ("python",),
    "baredsc": ("anndata", "matplotlib", "python"),
    "bctools": ("biopython", "python"),
    "blastxml": ("biopython", "python"),
    "cherri": ("biofilm",),
    "chopin2": ("numpy",),
    "cialign": ("numpy", "python"),
    "exonerate": ("biopython",),
    "extract-genomic-dna": ("python",),
    "hybpiper": ("biopython",),
    "panaroo": ("biopython",),
    # These tools are Python programs whose package sets no upper bound on the
    # interpreter. Alone in an environment the solver would give them the
    # newest Python; asking for python puts them on the app's 3.12, which is
    # what a workflow with a Python step gives them today. genomescope2 is
    # left out on purpose: its only build needs Python 3.13.
    **{
        environment: ("python",)
        for environment in (
            "abritamr", "busco", "bwameth", "chira", "crossmap",
            "gamma", "krakentools", "sniffles", "svim",
        )
    },
}
