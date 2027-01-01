"""SnpEff 5.2 effect annotation with an explicit local genome database."""

from __future__ import annotations

import asyncio
import re
import shutil
from pathlib import Path
from typing import Any

from bionodulo.nodes.builtin._choice_names import WHICH_GENETIC_CODE
from bionodulo.nodes.command_node import only_runs_its_command
from .adapter import (
    AnnotationCommandNode,
    path_value,
    validate_int,
    validate_materialized_directory,
    validate_materialized_file,
)
from .staging import stage_file


#: The codon tables of SnpEff's own config, verbatim from the pinned commit.
#: SnpEff reads them from the config file it is given, so a config without
#: them translates every chromosome with the standard code.
SNPEFF_CODON_TABLES: tuple[str, ...] = (
    "codon.Standard : TTT/F , TTC/F , TTA/L , TTG/L+ , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/* , TAG/* , TGT/C , TGC/C , TGA/* , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L+ , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I , ATC/I , ATA/I , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/K , AAG/K , AGT/S , AGC/S , AGA/R , AGG/R , GTT/V , GTC/V , GTA/V , GTG/V , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Vertebrate_Mitochondrial : TTT/F , TTC/F , TTA/L , TTG/L , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/* , TAG/* , TGT/C , TGC/C , TGA/W , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I+ , ATC/I+ , ATA/M+ , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/K , AAG/K , AGT/S , AGC/S , AGA/* , AGG/* , GTT/V , GTC/V , GTA/V , GTG/V+ , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Yeast_Mitochondrial : TTT/F , TTC/F , TTA/L , TTG/L , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/* , TAG/* , TGT/C , TGC/C , TGA/W , TGG/W , CTT/T , CTC/T , CTA/T , CTG/T , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I , ATC/I , ATA/M+ , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/K , AAG/K , AGT/S , AGC/S , AGA/R , AGG/R , GTT/V , GTC/V , GTA/V , GTG/V , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Mold_Mitochondrial : TTT/F , TTC/F , TTA/L+ , TTG/L+ , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/* , TAG/* , TGT/C , TGC/C , TGA/W , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L+ , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I+ , ATC/I+ , ATA/I+ , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/K , AAG/K , AGT/S , AGC/S , AGA/R , AGG/R , GTT/V , GTC/V , GTA/V , GTG/V+ , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Protozoan_Mitochondrial : TTT/F , TTC/F , TTA/L+ , TTG/L+ , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/* , TAG/* , TGT/C , TGC/C , TGA/W , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L+ , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I+ , ATC/I+ , ATA/I+ , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/K , AAG/K , AGT/S , AGC/S , AGA/R , AGG/R , GTT/V , GTC/V , GTA/V , GTG/V+ , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Coelenterate : TTT/F , TTC/F , TTA/L+ , TTG/L+ , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/* , TAG/* , TGT/C , TGC/C , TGA/W , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L+ , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I+ , ATC/I+ , ATA/I+ , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/K , AAG/K , AGT/S , AGC/S , AGA/R , AGG/R , GTT/V , GTC/V , GTA/V , GTG/V+ , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Mitochondrial : TTT/F , TTC/F , TTA/L+ , TTG/L+ , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/* , TAG/* , TGT/C , TGC/C , TGA/W , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L+ , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I+ , ATC/I+ , ATA/I+ , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/K , AAG/K , AGT/S , AGC/S , AGA/R , AGG/R , GTT/V , GTC/V , GTA/V , GTG/V+ , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Mycoplasma : TTT/F , TTC/F , TTA/L+ , TTG/L+ , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/* , TAG/* , TGT/C , TGC/C , TGA/W , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L+ , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I+ , ATC/I+ , ATA/I+ , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/K , AAG/K , AGT/S , AGC/S , AGA/R , AGG/R , GTT/V , GTC/V , GTA/V , GTG/V+ , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Spiroplasma : TTT/F , TTC/F , TTA/L+ , TTG/L+ , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/* , TAG/* , TGT/C , TGC/C , TGA/W , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L+ , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I+ , ATC/I+ , ATA/I+ , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/K , AAG/K , AGT/S , AGC/S , AGA/R , AGG/R , GTT/V , GTC/V , GTA/V , GTG/V+ , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Invertebrate_Mitochondrial : TTT/F , TTC/F , TTA/L , TTG/L+ , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/* , TAG/* , TGT/C , TGC/C , TGA/W , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I+ , ATC/I+ , ATA/M+ , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/K , AAG/K , AGT/S , AGC/S , AGA/S , AGG/S , GTT/V , GTC/V , GTA/V , GTG/V+ , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Ciliate_Nuclear : TTT/F , TTC/F , TTA/L , TTG/L , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/Q , TAG/Q , TGT/C , TGC/C , TGA/* , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I , ATC/I , ATA/I , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/K , AAG/K , AGT/S , AGC/S , AGA/R , AGG/R , GTT/V , GTC/V , GTA/V , GTG/V , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Dasycladacean_Nuclear : TTT/F , TTC/F , TTA/L , TTG/L , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/Q , TAG/Q , TGT/C , TGC/C , TGA/* , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I , ATC/I , ATA/I , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/K , AAG/K , AGT/S , AGC/S , AGA/R , AGG/R , GTT/V , GTC/V , GTA/V , GTG/V , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Hexamita_Nuclear : TTT/F , TTC/F , TTA/L , TTG/L , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/Q , TAG/Q , TGT/C , TGC/C , TGA/* , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I , ATC/I , ATA/I , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/K , AAG/K , AGT/S , AGC/S , AGA/R , AGG/R , GTT/V , GTC/V , GTA/V , GTG/V , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Echinoderm_Mitochondrial : TTT/F , TTC/F , TTA/L , TTG/L , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/* , TAG/* , TGT/C , TGC/C , TGA/W , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I , ATC/I , ATA/I , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/N , AAG/K , AGT/S , AGC/S , AGA/S , AGG/S , GTT/V , GTC/V , GTA/V , GTG/V+ , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Flatworm_Mitochondrial : TTT/F , TTC/F , TTA/L , TTG/L , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/* , TAG/* , TGT/C , TGC/C , TGA/W , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I , ATC/I , ATA/I , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/N , AAG/K , AGT/S , AGC/S , AGA/S , AGG/S , GTT/V , GTC/V , GTA/V , GTG/V+ , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Euplotid_Nuclear : TTT/F , TTC/F , TTA/L , TTG/L , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/* , TAG/* , TGT/C , TGC/C , TGA/C , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I , ATC/I , ATA/I , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/K , AAG/K , AGT/S , AGC/S , AGA/R , AGG/R , GTT/V , GTC/V , GTA/V , GTG/V , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Bacterial_and_Plant_Plastid : TTT/F , TTC/F , TTA/L , TTG/L+ , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/* , TAG/* , TGT/C , TGC/C , TGA/* , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L+ , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I+ , ATC/I+ , ATA/I+ , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/K , AAG/K , AGT/S , AGC/S , AGA/R , AGG/R , GTT/V , GTC/V , GTA/V , GTG/V+ , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Alternative_Yeast_Nuclear : TTT/F , TTC/F , TTA/L , TTG/L , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/* , TAG/* , TGT/C , TGC/C , TGA/* , TGG/W , CTT/L , CTC/L , CTA/L , CTG/S+ , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I , ATC/I , ATA/I , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/K , AAG/K , AGT/S , AGC/S , AGA/R , AGG/R , GTT/V , GTC/V , GTA/V , GTG/V , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Ascidian_Mitochondrial : TTT/F , TTC/F , TTA/L , TTG/L+ , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/* , TAG/* , TGT/C , TGC/C , TGA/W , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I , ATC/I , ATA/M+ , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/K , AAG/K , AGT/S , AGC/S , AGA/G , AGG/G , GTT/V , GTC/V , GTA/V , GTG/V+ , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Alternative_Flatworm_Mitochondrial : TTT/F , TTC/F , TTA/L , TTG/L , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/Y , TAG/* , TGT/C , TGC/C , TGA/W , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I , ATC/I , ATA/I , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/N , AAG/K , AGT/S , AGC/S , AGA/S , AGG/S , GTT/V , GTC/V , GTA/V , GTG/V , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Blepharisma_Macronuclear : TTT/F , TTC/F , TTA/L , TTG/L , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/* , TAG/Q , TGT/C , TGC/C , TGA/* , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I , ATC/I , ATA/I , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/K , AAG/K , AGT/S , AGC/S , AGA/R , AGG/R , GTT/V , GTC/V , GTA/V , GTG/V , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Chlorophycean_Mitochondrial : TTT/F , TTC/F , TTA/L , TTG/L , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/* , TAG/L , TGT/C , TGC/C , TGA/* , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I , ATC/I , ATA/I , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/K , AAG/K , AGT/S , AGC/S , AGA/R , AGG/R , GTT/V , GTC/V , GTA/V , GTG/V , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Trematode_Mitochondrial : TTT/F , TTC/F , TTA/L , TTG/L , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/* , TAG/* , TGT/C , TGC/C , TGA/W , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I , ATC/I , ATA/M , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/N , AAG/K , AGT/S , AGC/S , AGA/S , AGG/S , GTT/V , GTC/V , GTA/V , GTG/V+ , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Scenedesmus_obliquus_Mitochondrial : TTT/F , TTC/F , TTA/L , TTG/L , TCT/S , TCC/S , TCA/* , TCG/S , TAT/Y , TAC/Y , TAA/* , TAG/L , TGT/C , TGC/C , TGA/* , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I , ATC/I , ATA/I , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/K , AAG/K , AGT/S , AGC/S , AGA/R , AGG/R , GTT/V , GTC/V , GTA/V , GTG/V , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
    "codon.Thraustochytrium_Mitochondrial : TTT/F , TTC/F , TTA/* , TTG/L , TCT/S , TCC/S , TCA/S , TCG/S , TAT/Y , TAC/Y , TAA/* , TAG/* , TGT/C , TGC/C , TGA/* , TGG/W , CTT/L , CTC/L , CTA/L , CTG/L , CCT/P , CCC/P , CCA/P , CCG/P , CAT/H , CAC/H , CAA/Q , CAG/Q , CGT/R , CGC/R , CGA/R , CGG/R , ATT/I+ , ATC/I , ATA/I , ATG/M+ , ACT/T , ACC/T , ACA/T , ACG/T , AAT/N , AAC/N , AAA/K , AAG/K , AGT/S , AGC/S , AGA/R , AGG/R , GTT/V , GTC/V , GTA/V , GTG/V+ , GCT/A , GCC/A , GCA/A , GCG/A , GAT/D , GAC/D , GAA/E , GAG/E , GGT/G , GGC/G , GGA/G , GGG/G",
)

#: The names of a mitochondrion that get a table of their own. SnpEff reads a
#: name without "chr", so these are chrM and chrMT as well. Its own config marks
#: M and MT of every human genome this way, and its build documentation asks for
#: the entry on mitochondrial sequences.
MITOCHONDRIA = ("M", "MT")

#: The tables above that are the code of a mitochondrion, by whose it is
#: (https://www.ncbi.nlm.nih.gov/Taxonomy/Utils/wprintgc.cgi).
MITOCHONDRIAL_CODES = {
    "Vertebrate_Mitochondrial": "Vertebrates",
    "Invertebrate_Mitochondrial": "Insects, nematodes, molluscs and most other invertebrates",
    "Yeast_Mitochondrial": "Baker's yeast and its relatives",
    "Mold_Mitochondrial": "Molds and most other fungi",
    "Standard": "Plants: the standard code",
    "Protozoan_Mitochondrial": "Protozoa",
    "Coelenterate": "Corals, jellyfish and other coelenterates",
    "Echinoderm_Mitochondrial": "Echinoderms: sea urchins, starfish",
    "Flatworm_Mitochondrial": "Flatworms",
    "Alternative_Flatworm_Mitochondrial": "Flatworms, the alternative code",
    "Trematode_Mitochondrial": "Trematodes",
    "Ascidian_Mitochondrial": "Ascidians: sea squirts",
    "Chlorophycean_Mitochondrial": "Green algae of the Chlorophyceae",
    "Scenedesmus_obliquus_Mitochondrial": "Scenedesmus obliquus",
    "Thraustochytrium_Mitochondrial": "Thraustochytrium",
    "": "None: write no entry",
}
DEFAULT_MITOCHONDRIAL_CODE = "Vertebrate_Mitochondrial"

#: What SnpEff takes off the front of a chromosome name, in upper or lower case
#: (ChromosomeSimpleName at the pinned commit).
_CHROMOSOME_PREFIX = re.compile(r"\A(?:(?:chromosome|chromo|chr)[:_-]?|0)+(?=.)", re.IGNORECASE)
#: A line of a Java properties file: the key ends at the first "=", ":" or blank without a backslash.
_PROPERTY = re.compile(r"((?:\\.|[^\\:=\s])+)\s*[:=]?\s*(.*)")


def own_codon_tables(config: Path, genome: str) -> dict[str, str]:
    """The table a person's own config of *genome* gives each chromosome, by the name SnpEff knows the chromosome by."""
    try:
        text = config.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    tables: dict[str, str] = {}
    for line in re.sub(r"\\\n[ \t]*", "", text).splitlines():
        found = _PROPERTY.match(line.strip())
        if found is None or line.lstrip().startswith(("#", "!")):
            continue
        key, table = re.sub(r"\\(.)", r"\1", found.group(1)), found.group(2).strip()
        if key.startswith(f"{genome}.") and key.endswith(".codonTable"):
            chromosome = key[len(genome) + 1 : -len(".codonTable")]
            if chromosome:
                tables[_CHROMOSOME_PREFIX.sub("", chromosome)] = table
    return tables


class SnpEffNode(AnnotationCommandNode):
    """Annotate a VCF using one explicitly staged SnpEff predictor database."""

    NODE_ID = "snpeff"
    DISPLAY_NAME = "SnpEff"
    DESCRIPTION = "Annotate VCF records and predict variant effects with SnpEff 5.2."
    SEARCH_ALIASES = [
        "BioNodulo builtin",
        "SnpEff",
        "variant annotation",
        "effect prediction",
        "functional effect",
    ]
    RETURN_TYPES = ("VCF", "HTML_REPORT", "TSV")
    RETURN_NAMES = ("annotated_vcf", "summary_report", "genes_report")
    OUTPUT_FILENAMES = (
        "annotated_vcf.vcf",
        "summary_report.html",
        "summary_report.genes.txt",
    )
    STDOUT_OUTPUT_INDEX = 0
    REQUIRED_EXECUTABLES = ["snpEff", "java"]
    REQUIRED_CONDA_PACKAGES = ["snpeff", "openjdk"]
    CONDA_PACKAGE_CONSTRAINTS = {"snpeff": "5.2", "openjdk": "17.*"}
    VERSION = "5.2"
    CACHE_VERSION = "5.2-codontables"
    GIT_URL = "https://github.com/pcingola/SnpEff.git"
    GIT_COMMIT = "0c5e74f9b6ca6ed3db720177eb1f95b9d47d45f2"
    DOCUMENTATION_URL = "https://pcingola.github.io/SnpEff/snpeff/running/"
    SOURCE_URL = (
        "https://github.com/pcingola/SnpEff/blob/"
        "0c5e74f9b6ca6ed3db720177eb1f95b9d47d45f2/"
        "src/main/java/org/snpeff/snpEffect/commandLine/SnpEffCmdEff.java"
    )
    UPSTREAM_SOURCE = (
        "scripts/snpEff; src/main/java/org/snpeff/SnpEff.java; "
        "src/main/java/org/snpeff/snpEffect/commandLine/SnpEffCmdEff.java"
    )
    CITATION_DOIS = ["10.4161/fly.19695"]
    CITATION_URLS = ["https://doi.org/10.4161/fly.19695"]
    CITATION_TEXT = "A program for annotating and predicting the effects of SNPs."
    REQUIRED_PATH_INPUTS = ("vcf", "database")
    KEYED_WHEN_CHANGED = frozenset({"mitochondrial_code"})
    AUDIT_STATUS = "contract-checked-no-external-execution"
    _GENOME_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    EXIT_SEMANTICS = (
        "SnpEff returns 0 on success and calls System.exit(-1) for usage or runtime failures "
        "(observed as 255 by POSIX shells); individual record errors may still be logged during "
        "an otherwise successful run, and annotated VCF is captured directly from stdout."
    )

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "vcf": (("VCF", "VCF_GZ"), {"description": "Input VCF or bgzip-compressed VCF"}),
                "genome": ("STRING", {"description": "SnpEff genome version identifier"}),
                "database": (
                    "FILE",
                    {"description": "Explicit snpEffectPredictor.bin built for the selected genome/reference"},
                ),
            },
            "optional": {
                "data_dir": (
                    "DIRECTORY",
                    {
                        "description": (
                            "Optional SnpEff data root whose <genome> siblings are staged with the predictor"
                        )
                    },
                ),
                "memory": ("INT", {"default": 8, "min": 1, "max": 128}),
                "canonical": ("BOOLEAN", {"default": False}),
                "no_upstream": ("BOOLEAN", {"default": False}),
                "no_downstream": ("BOOLEAN", {"default": False}),
                "no_intergenic": ("BOOLEAN", {"default": False}),
                "mitochondrial_code": (
                    "STRING",
                    {
                        "default": DEFAULT_MITOCHONDRIAL_CODE,
                        "options": list(MITOCHONDRIAL_CODES),
                        "option_labels": MITOCHONDRIAL_CODES,
                        "description": (
                            "The codon table for a chromosome named M or MT (chrM, chrMT), by whose mitochondrion it "
                            f"is. {WHICH_GENETIC_CODE}. A table that <genome>/snpEff.config in data_dir names for "
                            "that chromosome counts before this one"
                        ),
                    },
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        genome = str(inputs.get("genome", ""))
        if not cls._GENOME_ID.fullmatch(genome):
            return (
                "Input 'genome' must be an unpadded SnpEff identifier containing only "
                "letters, digits, dots, underscores, or hyphens"
            )
        validation = validate_int(inputs.get("memory", 8), "memory", minimum=1, maximum=128)
        if validation is not True:
            return validation
        if cls._mitochondrial_code(inputs) not in MITOCHONDRIAL_CODES:
            return f"Input 'mitochondrial_code' must be empty or one of: {', '.join(filter(None, MITOCHONDRIAL_CODES))}"
        return True

    @staticmethod
    def _mitochondrial_code(inputs: dict[str, Any]) -> str:
        code = inputs.get("mitochondrial_code")
        return DEFAULT_MITOCHONDRIAL_CODE if code is None else str(code).strip()

    @classmethod
    def _mitochondrial_tables(cls, inputs: dict[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
        """The table this step writes for each name of a mitochondrion, and those the person's own config names.

        SnpEff ignores an entry of the genome's own config when the config it
        is started with has the same key, so nothing is written for a name
        that has one.
        """
        genome, data_dir = str(inputs.get("genome", "")), path_value(inputs.get("data_dir"))
        own: dict[str, str] = {}
        if data_dir and cls._GENOME_ID.fullmatch(genome):
            own = own_codon_tables(Path(data_dir) / genome / "snpEff.config", genome)
        code = cls._mitochondrial_code(inputs)
        written = {name: code for name in MITOCHONDRIA if code and name not in own}
        return written, {name: own[name] for name in MITOCHONDRIA if name in own}

    @classmethod
    def IS_CHANGED(cls, inputs: dict[str, Any]) -> Any:
        """The tables SnpEff works with, unless they are the ones every result had before there was a choice."""
        written, own = cls._mitochondrial_tables(inputs)
        tables = [(written | own).get(name) for name in MITOCHONDRIA]
        return None if set(tables) == {DEFAULT_MITOCHONDRIAL_CODE} else f"mitochondrial tables: {tables}"

    @classmethod
    def _mitochondrial_notes(cls, inputs: dict[str, Any]) -> list[str]:
        written, own = cls._mitochondrial_tables(inputs)
        notes = [f"Genetic code of chromosome {name}: {table}" for name, table in written.items()]
        notes += [f"Genetic code of chromosome {name}: {table}, from your own snpEff.config" for name, table in own.items()]
        if not notes:
            notes = [
                f"No genetic code is written for {' and '.join(MITOCHONDRIA)}: SnpEff reads them with the code of the "
                "whole genome, which is the standard one unless your own snpEff.config names another"
            ]
        return notes

    @only_runs_its_command
    async def run(self, **kwargs: Any) -> Any:
        context = kwargs.get("context")
        if context is not None and self.VALIDATE_INPUTS(kwargs) is True:
            for note in await asyncio.to_thread(self._mitochondrial_notes, kwargs):
                context.log("info", note)
        return await super().run(**kwargs)

    @classmethod
    def PREPARE_EXECUTION(cls, inputs: dict[str, Any], outputs: list[Path]) -> None:
        if not outputs:
            raise ValueError("SnpEff requires planned outputs before staging its predictor database")

        genome = str(inputs["genome"])
        mitochondrial_tables, _own = cls._mitochondrial_tables(inputs)
        prepared_root = outputs[0].parent / "snpeff_data"
        prepared_genome = prepared_root / genome
        prepared_database = prepared_genome / "snpEffectPredictor.bin"
        if prepared_root.is_symlink():
            raise ValueError("SnpEff prepared data root must not be a symbolic link")

        for key in ("vcf", "database"):
            validation = validate_materialized_file(inputs.get(key), key)
            if validation is not True:
                raise ValueError(str(validation))

        source_database = Path(path_value(inputs["database"]))
        source_root_value = path_value(inputs.get("data_dir"))
        source_root = Path(source_root_value) if source_root_value else None
        if source_root is not None:
            validation = validate_materialized_directory(source_root, "data_dir")
            if validation is not True:
                raise ValueError(str(validation))

        prepared_root_resolved = prepared_root.resolve()
        prepared_database_resolved = prepared_database.resolve()
        source_database_resolved = source_database.resolve()
        database_is_prepared = source_database_resolved == prepared_database_resolved
        if source_database_resolved.is_relative_to(prepared_root_resolved) and not database_is_prepared:
            raise ValueError("Input 'database' must not be inside the SnpEff prepared data root")

        source_root_resolved = source_root.resolve() if source_root is not None else None
        if (
            source_root_resolved is not None
            and source_root_resolved.is_relative_to(prepared_root_resolved)
            and source_root_resolved != prepared_root_resolved
        ):
            raise ValueError("Input 'data_dir' must not be nested inside the SnpEff prepared data root")
        if database_is_prepared and source_root_resolved not in (None, prepared_root_resolved):
            raise ValueError("An already prepared SnpEff database cannot be combined with a different data_dir")

        source_genome = source_root / genome if source_root is not None else None
        if source_genome is not None:
            validation = validate_materialized_directory(source_genome, f"data_dir/{genome}")
            if validation is not True:
                raise ValueError(str(validation))
            try:
                symlink = (
                    source_genome
                    if source_genome.is_symlink()
                    else next(
                        (entry for entry in source_genome.rglob("*") if entry.is_symlink()),
                        None,
                    )
                )
            except OSError as exc:
                raise ValueError(f"Input 'data_dir/{genome}' could not be inspected: {exc}") from exc
            if symlink is not None:
                raise ValueError(f"Input 'data_dir/{genome}' must not contain symbolic links: {symlink}")

        if not database_is_prepared and source_root_resolved != prepared_root_resolved:
            if prepared_root.is_symlink() or prepared_root.is_file():
                prepared_root.unlink()
            elif prepared_root.exists():
                shutil.rmtree(prepared_root)
            if source_genome is not None and source_genome.is_dir():
                shutil.copytree(
                    source_genome,
                    prepared_genome,
                    copy_function=lambda source, destination: str(stage_file(source, Path(destination))),
                )
            else:
                prepared_genome.mkdir(parents=True, exist_ok=True)

        staged_database = stage_file(
            source_database,
            prepared_database,
        )
        # SnpEff resolves a genome through its CONFIG. Without an entry the run
        # dies with "Property: '<genome>.genome' not found", because the bundled
        # snpEff.config only knows SnpEff's own published genomes -- which is
        # every custom or workflow-built database. Declare this one explicitly.
        config_path = prepared_root / "snpEff.config"
        config_path.write_text(
            "\n".join(
                [
                    f"data.dir = {prepared_root}",
                    *SNPEFF_CODON_TABLES,
                    f"{genome}.genome : {genome}",
                    *(f"{genome}.{name}.codonTable : {table}" for name, table in mitochondrial_tables.items()),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        source_vcf = Path(path_value(inputs["vcf"]))
        staged_vcf_name = "variants.vcf.gz" if source_vcf.name.lower().endswith(".vcf.gz") else "variants.vcf"
        staged_vcf = stage_file(source_vcf, outputs[0].parent / "inputs" / staged_vcf_name)
        inputs["config"] = str(config_path)
        inputs["data_dir"] = str(prepared_root)
        inputs["database"] = str(staged_database)
        inputs["vcf"] = str(staged_vcf)

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        cls.require_valid_inputs(inputs)
        output = Path(path_value(inputs.get("output", inputs.get("output_dir", "."))))
        data_dir = path_value(inputs.get("data_dir")) or str(output / "snpeff_data")
        config = path_value(inputs.get("config")) or str(Path(data_dir) / "snpEff.config")
        command = [
            "snpEff",
            f"-Xmx{inputs.get('memory', 8)}g",
            "-noLog",
            "-noDownload",
            "-v",
            "-c",
            config,
            "-dataDir",
            data_dir,
            "-stats",
            str(output / cls.OUTPUT_FILENAMES[1]),
        ]
        if inputs.get("canonical", False):
            command.append("-canon")
        if inputs.get("no_upstream", False):
            command.append("-no-upstream")
        if inputs.get("no_downstream", False):
            command.append("-no-downstream")
        if inputs.get("no_intergenic", False):
            command.append("-no-intergenic")
        command.extend([str(inputs["genome"]), path_value(inputs["vcf"])])
        return command
