"""Shared DIAMOND contracts for focused protein taxonomy nodes."""
# ruff: noqa: F403,F405
from __future__ import annotations

from bionodulo.nodes.builtin._choice_names import WHICH_GENETIC_CODE
from bionodulo.nodes.builtin._wrapped_tool_utils import *
from bionodulo.nodes.builtin.taxonomy_family.protein_contracts import ValidatedCommandContract
from bionodulo.nodes.command_node import NodeConfigError


DIAMOND_GIT_COMMIT = "4c026eae71032c8e71fd1b647086296562892e4a"
TOOLS_IUC_GIT_COMMIT = "8eb66da1f6f16fde92688ee6c500d2bcdc924a47"
# Need the taxonomy of the database, which a DAA file does not hold.
TAXONOMY_FIELDS = ("staxids", "sscinames", "sskingdoms", "skingdoms", "sphylums", "slineages")


def _above_zero(value: Any) -> bool:
    try:
        return value not in (None, "") and float(value) > 0
    except (TypeError, ValueError):
        return True


def _taxon_ids_from_file(path: str, name: str) -> str:
    """The taxon numbers of a list file, one per line, as DIAMOND takes them: joined by commas."""
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        raise NodeConfigError(f"{name}: the list of taxon numbers {path} cannot be read") from exc
    numbers = [line.strip() for line in lines if line.strip() and not line.startswith("#")]
    if not numbers or not all(number.isdigit() for number in numbers):
        raise NodeConfigError(f"{name}: the file {path} must hold one taxon number on each line")
    return ",".join(numbers)


class DiamondContractNode(ValidatedCommandContract):
    """DIAMOND 2.2.2 plus the exact Galaxy IUC wrapper authority."""

    GIT_URL = "https://github.com/bbuchfink/diamond.git"
    GIT_COMMIT = DIAMOND_GIT_COMMIT
    SOURCE_URL = f"https://github.com/bbuchfink/diamond/tree/{DIAMOND_GIT_COMMIT}"
    PACKAGE_CONSTRAINT = "diamond==2.2.2"
    GALAXY_WRAPPER_VERSION = "2.2.2+galaxy0"
    GALAXY_WRAPPER_GIT_URL = "https://github.com/galaxyproject/tools-iuc.git"
    GALAXY_WRAPPER_GIT_COMMIT = TOOLS_IUC_GIT_COMMIT
    GALAXY_WRAPPER_SOURCE_URL = (
        f"https://github.com/galaxyproject/tools-iuc/tree/{TOOLS_IUC_GIT_COMMIT}/tools/diamond"
    )
    EXIT_SEMANTICS = "DIAMOND or wrapper validation failures must produce a non-zero command result."


class _DiamondMakeDBContract(DiamondContractNode):
    """Build a DIAMOND protein database from FASTA."""

    LEGACY_NODE_ID = "diamond_makedb"
    DISPLAY_NAME = "DIAMOND MakeDB"
    REQUIRED_CONDA_PACKAGES = ["diamond"]
    CATEGORY = "databases"
    DESCRIPTION = "Build a DIAMOND .dmnd protein database from FASTA, optionally with taxonomy files."
    SEARCH_ALIASES = [BIONODULO_BUILTIN_ALIAS, "diamond", "makedb", "protein database", "dmnd"]
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("database",)
    REQUIRED_EXECUTABLES = ["diamond"]
    DOCUMENTATION_URL = "https://github.com/bbuchfink/diamond/wiki"
    CITATION_DOIS = ["10.1038/s41592-021-01101-x"]
    CITATION_URLS = ["https://doi.org/10.1038/s41592-021-01101-x"]
    CITATION_TEXT = "Sensitive protein alignments at tree-of-life scale using DIAMOND."
    VERSION = "2.2.2"

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        cmd = [
            "diamond",
            "makedb",
            "--threads",
            str(inputs.get("threads", 12)),
            "--in",
            str(inputs.get("infile", "")),
            "--db",
            f"{_out(inputs)}/database",
        ]
        _add_if_value(cmd, "--taxonmap", inputs.get("taxonmap"))
        _add_if_value(cmd, "--taxonnodes", inputs.get("taxonnodes"))
        _add_if_value(cmd, "--taxonnames", inputs.get("taxonnames"))
        return cmd

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / "database.dmnd"]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "infile": ("FASTA", {"description": "Protein FASTA reference"}),
                "threads": ("INT", {"default": 12, "min": 1, "max": 128, "display": "slider"}),
            },
            "optional": {
                "taxonmap": ("TSV", {"description": "Protein accession to taxid mapping", "advanced": True}),
                "taxonnodes": ("TSV", {"description": "NCBI nodes.dmp", "advanced": True}),
                "taxonnames": ("TSV", {"description": "NCBI names.dmp", "advanced": True}),
            },
            "hidden": {"output": ("STRING", {})},
        }

class _DiamondAlignContract(DiamondContractNode):
    """Align protein or translated nucleotide queries with DIAMOND."""

    LEGACY_NODE_ID = "diamond_align"
    DISPLAY_NAME = "DIAMOND Align"
    REQUIRED_CONDA_PACKAGES = ["diamond"]
    CATEGORY = "alignment"
    DESCRIPTION = "Run DIAMOND blastp or blastx searches against a protein database."
    SEARCH_ALIASES = [BIONODULO_BUILTIN_ALIAS, "diamond", "blastp", "blastx", "protein alignment", "translated search"]
    RETURN_TYPES = ("TSV",)
    RETURN_NAMES = ("matches",)
    REQUIRED_EXECUTABLES = ["diamond"]
    DOCUMENTATION_URL = "https://github.com/bbuchfink/diamond/wiki"
    CITATION_DOIS = ["10.1038/s41592-021-01101-x"]
    CITATION_URLS = ["https://doi.org/10.1038/s41592-021-01101-x"]
    CITATION_TEXT = "Sensitive protein alignments at tree-of-life scale using DIAMOND."
    VERSION = "2.2.2"

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        outfmt = str(inputs.get("outfmt", "6 qseqid sseqid pident length evalue bitscore")).split()
        cmd = [
            "diamond",
            str(inputs.get("method", "blastp")),
            "--threads",
            str(inputs.get("threads", 12)),
            "--db",
            str(inputs.get("database", "")),
            "--query",
            str(inputs.get("query", "")),
            "--out",
            f"{_out(inputs)}/matches.tsv",
            "--outfmt",
            *outfmt,
        ]
        sensitivity = str(inputs.get("sensitivity", ""))
        if sensitivity:
            cmd.append(sensitivity)
        _add_if_value(cmd, "--evalue", inputs.get("evalue"))
        _add_if_value(cmd, "--max-target-seqs", inputs.get("max_target_seqs"))
        _add_if_value(cmd, "--matrix", inputs.get("matrix"))
        if inputs.get("method") == "blastx":
            _add_if_value(cmd, "--query-gencode", inputs.get("query_gencode"))
            _add_if_value(cmd, "--strand", inputs.get("query_strand"))
            _add_if_value(cmd, "--min-orf", inputs.get("min_orf"))
        if inputs.get("no_self_hits"):
            cmd.append("--no-self-hits")
        return cmd

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / "matches.tsv"]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if inputs.get("method") == "blastx" and inputs.get("no_self_hits"):
            return "no_self_hits works only with method blastp; switch it off for blastx"
        outfmt = str(inputs.get("outfmt", "")).split()
        if outfmt[:1] in (["100"], ["daa"]):
            return f"outfmt {outfmt[0]} (DAA) is not possible in this node; use the node Diamond (bg_diamond) for a DAA file"
        return super().VALIDATE_INPUTS(inputs)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "query": ("FASTA", {"description": "Protein or nucleotide query FASTA"}),
                "database": ("FILE", {"description": "DIAMOND .dmnd database"}),
                "method": ("STRING", {"default": "blastp", "options": ["blastp", "blastx"]}),
                "threads": ("INT", {"default": 12, "min": 1, "max": 128, "display": "slider"}),
            },
            "optional": {
                "sensitivity": ("STRING", {"default": "", "options": ["", "--fast", "--sensitive", "--more-sensitive", "--very-sensitive", "--ultra-sensitive"]}),
                "evalue": ("FLOAT", {"default": 0.001, "min": 0}),
                "max_target_seqs": ("INT", {"default": 25, "min": 1}),
                "matrix": ("STRING", {"default": "BLOSUM62", "advanced": True}),
                "outfmt": (
                    "STRING",
                    {
                        "default": "6 qseqid sseqid pident length evalue bitscore",
                        "description": (
                            "Table format 6 with its fields; the result is typed as a table, "
                            "so use the node Diamond (bg_diamond) for XML, SAM, JSON or DAA"
                        ),
                        "advanced": True,
                    },
                ),
                "query_gencode": (
                    "INT",
                    {
                        "default": 1,
                        "advanced": True,
                        "description": f"NCBI genetic code to translate the query with, for blastx: 1 standard, 11 most bacteria. {WHICH_GENETIC_CODE}",
                    },
                ),
                "query_strand": ("STRING", {"default": "both", "options": ["both", "plus", "minus"], "advanced": True}),
                "min_orf": (
                    "INT",
                    {
                        "default": 20,
                        "min": 1,
                        "description": (
                            "blastx: shortest open reading frame to search; DIAMOND itself would take 40 "
                            "for queries of 100 letters and more"
                        ),
                        "advanced": True,
                    },
                ),
                "no_self_hits": (
                    "BOOLEAN",
                    {"default": False, "description": "blastp only: leave out identical self hits", "advanced": True},
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

class _DiamondGalaxyMixin:
    REQUIRED_CONDA_PACKAGES = ["diamond"]
    REQUIRED_EXECUTABLES = ["diamond"]
    DOCUMENTATION_URL = "https://github.com/bbuchfink/diamond/wiki"
    CITATION_DOIS = [DIAMOND_CITATION_DOI]
    CITATION_URLS = [f"{DOI_URL}{DIAMOND_CITATION_DOI}"]
    CITATION_TEXT = DIAMOND_CITATION_TEXT
    VERSION = "2.2.2+galaxy0"

    @classmethod
    def _outfmt(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("outfmt", "6") or "6")

    @classmethod
    def _output_filename(cls, inputs: dict[str, Any]) -> str:
        return DIAMOND_OUTPUT_FORMATS.get(cls._outfmt(inputs), DIAMOND_OUTPUT_FORMATS["6"])[2]

    @classmethod
    def _selected_fields(cls, inputs: dict[str, Any]) -> list[str]:
        fields = _as_list(inputs.get("fields"))
        if len(fields) == 1 and " " in fields[0]:
            fields = [field for field in fields[0].replace(",", " ").split() if field]
        elif len(fields) == 1 and "," in fields[0]:
            fields = [field for field in fields[0].split(",") if field]
        return fields or DIAMOND_DEFAULT_FIELDS.copy()

    @classmethod
    def _add_output_args(cls, cmd: list[str], inputs: dict[str, Any]) -> None:
        outfmt = cls._outfmt(inputs)
        cmd.extend(["--outfmt", outfmt])
        if outfmt in {"6", "104"}:
            cmd.extend(cls._selected_fields(inputs))
            if outfmt == "6":
                cmd.extend(["--header", str(inputs.get("header", "0") or "0")])
        cmd.extend(["--out", f"{_out(inputs)}/{cls._output_filename(inputs)}"])
        if outfmt == "102" and inputs.get("include_lineage"):
            cmd.append("--include-lineage")

    @classmethod
    def _add_hit_filter_args(cls, cmd: list[str], inputs: dict[str, Any]) -> None:
        if str(inputs.get("hit_filter_select", "max") or "max") == "max":
            max_target_seqs = inputs.get("max_target_seqs")
            cmd.extend(["--max-target-seqs", str(25 if max_target_seqs in (None, "") else max_target_seqs)])
        else:
            cmd.extend(["--top", str(inputs.get("top", 0) or 0)])

    @classmethod
    def _add_identity_filter_args(cls, cmd: list[str], inputs: dict[str, Any]) -> None:
        for flag, name in (("--id", "id"), ("--approx-id", "approx_id")):
            if _above_zero(inputs.get(name)):
                cmd.extend([flag, str(inputs[name])])
        _add_if_value(cmd, "--query-cover", inputs.get("query_cover", 0))
        _add_if_value(cmd, "--subject-cover", inputs.get("subject_cover", 0))

    @classmethod
    def _add_score_filter_args(cls, cmd: list[str], inputs: dict[str, Any]) -> None:
        if str(inputs.get("filter_score_select", "evalue") or "evalue") == "evalue":
            cmd.extend(["--evalue", str(inputs.get("evalue", 0.001) or 0.001)])
        else:
            cmd.extend(["--min-score", str(inputs.get("min_score", 0) or 0)])

    @classmethod
    def _add_taxon_filter(cls, cmd: list[str], inputs: dict[str, Any], *, prefix: str = "") -> None:
        selector_key = "tax_exclude_select" if prefix == "tax_exclude_" else "tax_select"
        selector = str(inputs.get(selector_key, "no") or "no")
        key = "taxon_exclude" if prefix == "tax_exclude_" else "taxonlist"
        flag = "--taxon-exclude" if prefix == "tax_exclude_" else "--taxonlist"
        value = inputs.get(key)
        if selector == "file" and value:
            value = _taxon_ids_from_file(str(value), key)
        if selector in {"list", "file"}:
            _add_if_value(cmd, flag, value)

    @classmethod
    def _selected_optional_query_outputs(cls, inputs: dict[str, Any]) -> list[str]:
        return _as_list(inputs.get("output_unal"))

    @classmethod
    def _query_ext_is_fastq(cls, inputs: dict[str, Any]) -> bool:
        return "fastq" in Path(str(inputs.get("query", ""))).suffixes or "fastq" in str(inputs.get("query", "")).lower()

    @classmethod
    def _planned_outputs(cls, inputs: dict[str, Any], output_dir: str | Path, node_id: str) -> list[Path]:
        out = Path(output_dir) / node_id
        out.mkdir(parents=True, exist_ok=True)
        outputs = [out / cls._output_filename(inputs)]
        selected = cls._selected_optional_query_outputs(inputs)
        query_ext = "fastq" if cls._query_ext_is_fastq(inputs) else "fasta"
        if "--un" in selected:
            outputs.append(out / f"unaligned_queries.{query_ext}")
        if "--al" in selected:
            outputs.append(out / f"aligned_queries.{query_ext}")
        if inputs.get("log"):
            outputs.append(out / "diamond.log")
        return outputs

    @classmethod
    def _validate_common(cls, inputs: dict[str, Any]) -> bool | str:
        outfmt = cls._outfmt(inputs)
        if outfmt not in DIAMOND_OUTPUT_FORMATS:
            return f"outfmt must be one of: {', '.join(DIAMOND_OUTPUT_FORMATS)}"
        selected = cls._selected_optional_query_outputs(inputs)
        unsupported = [name for name in selected if name not in {"--un", "--al"}]
        if unsupported:
            return f"output_unal contains unsupported values: {', '.join(unsupported)}"
        hit_filter = str(inputs.get("hit_filter_select", "max") or "max")
        if hit_filter not in {"max", "top"}:
            return "hit_filter_select must be one of: max, top"
        filter_score = str(inputs.get("filter_score_select", "evalue") or "evalue")
        if filter_score not in {"evalue", "min-score"}:
            return "filter_score_select must be one of: evalue, min-score"
        return True

class _GalaxyDiamondMakeDBContract(_DiamondMakeDBContract):
    """Galaxy wrapper-compatible DIAMOND makedb node."""

    LEGACY_NODE_ID = "bg_diamond_makedb"
    DISPLAY_NAME = "Diamond makedb"
    CATEGORY = "databases"
    DESCRIPTION = "Build a DIAMOND protein database from a FASTA file, optionally including taxonomy data."
    SEARCH_ALIASES = [BIONODULO_BUILTIN_ALIAS, "bg_diamond_makedb", "diamond", "Diamond makedb", "makedb", "protein database", "dmnd"]
    VERSION = "2.2.2+galaxy0"

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        cmd = [
            "diamond",
            "makedb",
            "--threads",
            str(inputs.get("threads", 12)),
            "--in",
            str(inputs.get("infile", "")),
            "--db",
            f"{_out(inputs)}/database",
        ]
        if str(inputs.get("tax_select", "no") or "no") == "yes":
            _add_if_value(cmd, "--taxonmap", inputs.get("taxonmap"))
            _add_if_value(cmd, "--taxonnodes", inputs.get("taxonnodes"))
            _add_if_value(cmd, "--taxonnames", inputs.get("taxonnames"))
        elif str(inputs.get("tax_select", "no") or "no") == "yes_cached":
            taxonomy_path = str(inputs.get("ncbi_taxonomy", "")).rstrip("/")
            if taxonomy_path:
                cmd.extend(
                    [
                        "--taxonmap",
                        f"{taxonomy_path}/prot.accession2taxid",
                        "--taxonnodes",
                        f"{taxonomy_path}/nodes.dmp",
                        "--taxonnames",
                        f"{taxonomy_path}/names.dmp",
                    ]
                )
        return cmd

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / "database.dmnd"]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not str(inputs.get("infile", "")).strip():
            return "infile is required"
        tax_select = str(inputs.get("tax_select", "no") or "no")
        if tax_select not in {"no", "yes", "yes_cached"}:
            return "tax_select must be one of: no, yes, yes_cached"
        if tax_select == "yes" and not all(inputs.get(name) for name in ("taxonmap", "taxonnodes", "taxonnames")):
            return "taxonmap, taxonnodes, and taxonnames are required when tax_select=yes"
        if tax_select == "yes_cached" and not str(inputs.get("ncbi_taxonomy", "")).strip():
            return "ncbi_taxonomy is required when tax_select=yes_cached"
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "infile": ("FASTA", {"description": "Input reference file in FASTA format"}),
            },
            "optional": {
                "threads": ("INT", {"default": 12, "min": 1, "max": 128, "display": "slider"}),
                "tax_select": (
                    "STRING",
                    {
                        "default": "no",
                        "options": ["no", "yes", "yes_cached"],
                        "description": "Add taxonomy data from history files or a cached NCBI taxonomy directory",
                    },
                ),
                "taxonmap": ("TSV", {"default": "", "description": "Protein accession to taxid mapping", "advanced": True}),
                "taxonnodes": ("TSV", {"default": "", "description": "NCBI taxonomy nodes.dmp", "advanced": True}),
                "taxonnames": ("TSV", {"default": "", "description": "NCBI taxonomy names.dmp", "advanced": True}),
                "ncbi_taxonomy": (
                    "DIRECTORY",
                    {"default": "", "description": "Cached NCBI taxonomy directory for tax_select=yes_cached", "advanced": True},
                ),
            },
            "hidden": {"output": ("STRING", {})},
        }

class _GalaxyDiamondContract(_DiamondGalaxyMixin, DiamondContractNode):
    """Galaxy wrapper-compatible DIAMOND alignment node."""

    LEGACY_NODE_ID = "bg_diamond"
    DISPLAY_NAME = "Diamond"
    CATEGORY = "alignment"
    DESCRIPTION = "Align protein or translated nucleotide sequences against a protein database with DIAMOND."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "bg_diamond",
        "diamond",
        "Diamond",
        "blastp",
        "blastx",
        "protein alignment",
        "translated search",
        "DAA",
    ]
    RETURN_TYPES = tuple(value[0] for value in DIAMOND_OUTPUT_FORMATS.values()) + ("FASTA", "FASTA", "TXT")
    RETURN_NAMES = tuple(value[1] for value in DIAMOND_OUTPUT_FORMATS.values()) + (
        "unaligned_queries",
        "aligned_queries",
        "log_file",
    )

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str | list[str]:
        method = str(inputs.get("method", "blastp") or "blastp")
        cmd = [
            "diamond",
            method,
            "--threads",
            str(inputs.get("threads", 12)),
            "--db",
            str(inputs.get("database", "")),
            "--query",
            str(inputs.get("query", "")),
        ]
        if method == "blastx":
            _add_if_value(cmd, "--query-gencode", inputs.get("query_gencode", 1))
            _add_if_value(cmd, "--strand", inputs.get("query_strand", "both"))
            _add_if_value(cmd, "--min-orf", inputs.get("min_orf", 1))
            if inputs.get("frameshift"):
                cmd.extend(["--frameshift", str(inputs.get("frameshift"))])
                if inputs.get("range_culling"):
                    cmd.append("--range-culling")
        elif inputs.get("no_self_hits"):
            cmd.append("--no-self-hits")
        cls._add_output_args(cmd, inputs)
        if cls._outfmt(inputs) != "100":
            cmd.extend(["--compress", "0"])
        sensitivity = str(inputs.get("sensitivity", "") or "")
        if sensitivity:
            cmd.append(sensitivity)
        _add_if_value(cmd, "--gapopen", inputs.get("gapopen"))
        _add_if_value(cmd, "--gapextend", inputs.get("gapextend"))
        cmd.extend(
            [
                "--matrix",
                str(inputs.get("matrix", "BLOSUM62") or "BLOSUM62"),
                "--comp-based-stats",
                str(inputs.get("comp_based_stats", "1") or "1"),
                "--masking",
                str(inputs.get("masking", "tantan") or "tantan"),
            ]
        )
        cls._add_hit_filter_args(cmd, inputs)
        cls._add_score_filter_args(cmd, inputs)
        cls._add_identity_filter_args(cmd, inputs)
        _add_if_value(cmd, "--block-size", inputs.get("block_size", 2))
        query_ext = "fastq" if cls._query_ext_is_fastq(inputs) else "fasta"
        selected = cls._selected_optional_query_outputs(inputs)
        if "--un" in selected:
            cmd.extend(["--un", f"{_out(inputs)}/unaligned_queries.{query_ext}", "--unfmt", query_ext])
        if "--al" in selected:
            cmd.extend(["--al", f"{_out(inputs)}/aligned_queries.{query_ext}", "--alfmt", query_ext])
        _add_if_value(cmd, "--max-hsps", inputs.get("max_hsps"))
        cls._add_taxon_filter(cmd, inputs)
        cls._add_taxon_filter(cmd, inputs, prefix="tax_exclude_")
        _add_if_value(cmd, "--seed-cut", inputs.get("seed_cut"))
        if inputs.get("freq_masking"):
            cmd.append("--freq-masking")
        _add_if_value(cmd, "--motif-masking", inputs.get("motif_masking"))
        _add_if_value(cmd, "--soft-masking", inputs.get("soft_masking", "0"))
        if inputs.get("iterate"):
            cmd.append("--iterate")
        if inputs.get("swipe"):
            cmd.append("--swipe")
        cmd.extend(["--algo", str(inputs.get("algo", "0") or "0")])
        _add_if_value(cmd, "--global-ranking", inputs.get("global_ranking"))
        cmd.extend(
            [
                "--index-chunks",
                str(inputs.get("index_chunks", 4) or 4),
                "--file-buffer-size",
                str(inputs.get("file_buffer_size", 67108864) or 67108864),
            ]
        )
        if inputs.get("log"):
            cmd.append("--log")
            # DIAMOND writes the log to stderr only.
            log = shlex.quote(f"{_out(inputs)}/diamond.log")
            return f"set -o pipefail && {_shell_join(cmd)} 2>&1 | tee {log} >&2"
        return cmd

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        return cls._planned_outputs(inputs, output_dir, cls.NODE_ID)

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not str(inputs.get("query", "")).strip():
            return "query is required"
        if not str(inputs.get("database", "")).strip():
            return "database is required"
        method = str(inputs.get("method", "blastp") or "blastp")
        if method not in {"blastp", "blastx"}:
            return "method must be one of: blastp, blastx"
        common_validation = cls._validate_common(inputs)
        if common_validation is not True:
            return common_validation
        if _above_zero(inputs.get("id")) and _above_zero(inputs.get("approx_id")):
            return "id and approx_id cannot both be set; DIAMOND filters by one of them, set the other to 0"
        if all(
            str(inputs.get(selector, "no") or "no") != "no" and inputs.get(name)
            for selector, name in (("tax_select", "taxonlist"), ("tax_exclude_select", "taxon_exclude"))
        ):
            return "taxonlist and taxon_exclude cannot both be used; set tax_select or tax_exclude_select to no"
        comp_based_stats = str(inputs.get("comp_based_stats", "1") or "1")
        if method == "blastx" and comp_based_stats not in {"0", "1"}:
            return f"comp_based_stats {comp_based_stats} is not possible with method blastx; use 0 or 1"
        if inputs.get("swipe") and str(inputs.get("motif_masking", "")) == "1":
            return "motif_masking 1 cannot be used with swipe; leave motif_masking empty or set it to 0"
        if inputs.get("freq_masking") and _above_zero(inputs.get("seed_cut")):
            return "freq_masking and seed_cut cannot both be used; switch freq_masking off or leave seed_cut empty"
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "query": ("FASTA", {"description": "Input query file in FASTA or FASTQ format"}),
                "database": ("FILE", {"description": "DIAMOND .dmnd database or staged Galaxy database path"}),
                "method": ("STRING", {"default": "blastp", "options": ["blastp", "blastx"], "description": "Alignment mode"}),
            },
            "optional": {
                "threads": ("INT", {"default": 12, "min": 1, "max": 128, "display": "slider"}),
                "outfmt": ("STRING", {"default": "6", "options": list(DIAMOND_OUTPUT_FORMATS), "description": "DIAMOND output format"}),
                "fields": (
                    "STRING_LIST",
                    {"default": DIAMOND_DEFAULT_FIELDS.copy(), "multiple": True, "options": DIAMOND_FIELD_OPTIONS},
                ),
                "header": ("STRING", {"default": "0", "options": ["0", "simple", "verbose"], "advanced": True}),
                "sensitivity": ("STRING", {"default": "", "options": DIAMOND_SENSITIVITY_OPTIONS}),
                "filter_score_select": ("STRING", {"default": "evalue", "options": ["evalue", "min-score"]}),
                "evalue": ("FLOAT", {"default": 0.001, "min": 0}),
                "min_score": ("INT", {"default": 0, "min": 0}),
                "hit_filter_select": ("STRING", {"default": "max", "options": ["max", "top"]}),
                "max_target_seqs": ("INT", {"default": 25, "min": 0, "description": "Targets to report per query; 0 for all"}),
                "top": ("INT", {"default": 0, "min": 0, "max": 100}),
                "id": (
                    "FLOAT",
                    {"default": 0, "min": 0, "max": 100, "description": "Minimum identity in percent; not with approx_id"},
                ),
                "approx_id": (
                    "FLOAT",
                    {"default": 0, "min": 0, "max": 100, "description": "Minimum approximate identity in percent; not with id"},
                ),
                "query_cover": ("FLOAT", {"default": 0, "min": 0, "max": 100}),
                "subject_cover": ("FLOAT", {"default": 0, "min": 0, "max": 100}),
                "matrix": ("STRING", {"default": "BLOSUM62", "advanced": True}),
                "gapopen": ("INT", {"default": "", "advanced": True}),
                "gapextend": ("INT", {"default": "", "advanced": True}),
                "comp_based_stats": (
                    "STRING",
                    {
                        "default": "1",
                        "options": ["0", "1", "2", "3", "4", "5"],
                        "option_labels": {
                            "0": "Off",
                            "1": "Scores corrected by composition",
                            "2": "Same as 3",
                            "3": "Matrix adjusted where needed or else as 1",
                            "4": "Matrix adjusted for every alignment",
                            "5": "Matrix adjusted where needed or else by plain statistics",
                        },
                        "description": (
                            "How the scores allow for sequences of unusual composition; blastx takes only 0 and 1. "
                            "Leave 1 for a search; 3 to 5 come closer to NCBI BLAST and are slower. 0 lets more "
                            "chance hits through"
                        ),
                        "advanced": True,
                    },
                ),
                "masking": ("STRING", {"default": "tantan", "options": ["none", "tantan", "seg"], "advanced": True}),
                "query_gencode": (
                    "INT",
                    {
                        "default": 1,
                        "min": 1,
                        "advanced": True,
                        "description": f"NCBI genetic code to translate the query with, for blastx: 1 standard, 11 most bacteria. {WHICH_GENETIC_CODE}",
                    },
                ),
                "query_strand": ("STRING", {"default": "both", "options": ["both", "plus", "minus"], "advanced": True}),
                "min_orf": ("INT", {"default": 1, "min": 1, "advanced": True}),
                "frameshift": ("INT", {"default": "", "advanced": True}),
                "range_culling": ("BOOLEAN", {"default": False, "advanced": True}),
                "tax_select": ("STRING", {"default": "no", "options": ["no", "list", "file"], "advanced": True}),
                "taxonlist": (
                    "STRING",
                    {
                        "default": "",
                        "description": "Taxon numbers separated by commas, or in file mode the path of a list with one per line",
                        "advanced": True,
                    },
                ),
                "tax_exclude_select": ("STRING", {"default": "no", "options": ["no", "list", "file"], "advanced": True}),
                "taxon_exclude": (
                    "STRING",
                    {
                        "default": "",
                        "description": "Taxon numbers separated by commas, or in file mode the path of a list with one per line",
                        "advanced": True,
                    },
                ),
                "output_unal": (
                    "STRING_LIST",
                    {"default": [], "multiple": True, "options": ["--un", "--al"], "description": "Optional query FASTA/FASTQ outputs"},
                ),
                "log": ("BOOLEAN", {"default": False, "description": "Output a DIAMOND log file"}),
                "max_hsps": ("INT", {"default": "", "min": 0, "advanced": True}),
                "seed_cut": ("FLOAT", {"default": "", "min": 0, "advanced": True}),
                "freq_masking": ("BOOLEAN", {"default": False, "advanced": True}),
                "motif_masking": (
                    "STRING",
                    {
                        "default": "",
                        "options": ["", "0", "1"],
                        "option_labels": {
                            "": "DIAMOND chooses by its sensitivity",
                            "0": "Not masked",
                            "1": "Masked",
                        },
                        "description": (
                            "Mask abundant motifs: 1 on, 0 off; empty leaves it to DIAMOND, which has it on up to "
                            "--sensitive. Take 0 when the motif itself is what you look for"
                        ),
                        "advanced": True,
                    },
                ),
                "soft_masking": ("STRING", {"default": "0", "options": ["0", "seg", "tantan"], "advanced": True}),
                "iterate": ("BOOLEAN", {"default": False, "advanced": True}),
                "swipe": ("BOOLEAN", {"default": False, "advanced": True}),
                "algo": (
                    "STRING",
                    {
                        "default": "0",
                        "options": ["0", "1", "ctg"],
                        "option_labels": {
                            "0": "Double-indexed, for large query files",
                            "1": "Query-indexed, for small query files",
                            "ctg": "Contiguous seeds, for small query files",
                        },
                        "description": (
                            "How DIAMOND looks for seeds. It changes the speed most and the hits slightly, so keep "
                            "one choice for searches you compare"
                        ),
                        "advanced": True,
                    },
                ),
                "global_ranking": ("INT", {"default": "", "min": 0, "advanced": True}),
                "block_size": (
                    "FLOAT",
                    {
                        "default": 2,
                        "min": 0,
                        "description": "Billions of letters per block; DIAMOND itself takes 0.4 with --very-sensitive and --ultra-sensitive",
                        "advanced": True,
                    },
                ),
                "index_chunks": ("INT", {"default": 4, "min": 1, "advanced": True}),
                "file_buffer_size": ("INT", {"default": 67108864, "min": 1, "advanced": True}),
                "include_lineage": ("BOOLEAN", {"default": False, "advanced": True}),
                "no_self_hits": ("BOOLEAN", {"default": True, "advanced": True}),
            },
            "hidden": {"output": ("STRING", {})},
        }

class _GalaxyDiamondViewContract(_DiamondGalaxyMixin, DiamondContractNode):
    """Galaxy wrapper-compatible DIAMOND view node."""

    LEGACY_NODE_ID = "bg_diamond_view"
    DISPLAY_NAME = "Diamond view"
    CATEGORY = "alignment"
    DESCRIPTION = "Generate formatted DIAMOND output from DAA alignment files."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "bg_diamond_view",
        "diamond",
        "Diamond view",
        "DAA",
        "diamond view",
        "BLAST XML",
        "SAM",
    ]
    RETURN_TYPES = tuple(value[0] for value in DIAMOND_OUTPUT_FORMATS.values())
    RETURN_NAMES = tuple(value[1] for value in DIAMOND_OUTPUT_FORMATS.values())

    OUTPUT_FORMATS = [outfmt for outfmt in DIAMOND_OUTPUT_FORMATS if outfmt != "102"]
    FIELDS = [field for field in DIAMOND_FIELD_OPTIONS if field not in TAXONOMY_FIELDS]
    SEARCH_FILTERS = ("id", "approx_id", "query_cover", "subject_cover")

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str | list[str]:
        daa = str(inputs.get("daa", ""))
        # diamond view adds .daa to a name that ends otherwise.
        linked = daa if daa.endswith(".daa") else f"{_out(inputs)}/input.daa"
        cmd = [
            "diamond",
            "view",
            "--threads",
            str(inputs.get("threads", 1)),
            "--daa",
            linked,
        ]
        cls._add_output_args(cmd, inputs)
        cls._add_hit_filter_args(cmd, inputs)
        if inputs.get("forwardonly"):
            cmd.append("--forwardonly")
        if linked != daa:
            return f"{_shell_join(['ln', '-sf', daa, linked])} && {_shell_join(cmd)}"
        return cmd

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / cls._output_filename(inputs)]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not str(inputs.get("daa", "")).strip():
            return "daa is required"
        common_validation = cls._validate_common(inputs)
        if common_validation is not True:
            return common_validation
        outfmt = cls._outfmt(inputs)
        if outfmt == "102":
            return "outfmt 102 is not possible here, a DAA file holds no taxonomy; choose it in the node Diamond (bg_diamond)"
        taxonomy = [field for field in cls._selected_fields(inputs) if field in TAXONOMY_FIELDS]
        if outfmt in {"6", "104"} and taxonomy:
            return (
                f"fields cannot hold {', '.join(taxonomy)}, a DAA file holds no taxonomy; "
                "choose them in the node Diamond (bg_diamond)"
            )
        for name in cls.SEARCH_FILTERS:
            if _above_zero(inputs.get(name)):
                return f"{name} cannot filter a DAA file; set it to 0 here and use it in the node Diamond (bg_diamond)"
        return True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "daa": ("FILE", {"description": "Input DIAMOND DAA alignment file"}),
            },
            "optional": {
                "threads": ("INT", {"default": 1, "min": 1, "max": 128, "display": "slider"}),
                "outfmt": ("STRING", {"default": "6", "options": cls.OUTPUT_FORMATS, "description": "DIAMOND output format"}),
                "fields": (
                    "STRING_LIST",
                    {"default": DIAMOND_DEFAULT_FIELDS.copy(), "multiple": True, "options": cls.FIELDS},
                ),
                "header": ("STRING", {"default": "0", "options": ["0", "simple", "verbose"], "advanced": True}),
                "hit_filter_select": ("STRING", {"default": "max", "options": ["max", "top"]}),
                "max_target_seqs": ("INT", {"default": 25, "min": 0, "description": "Targets to report per query; 0 for all"}),
                "top": ("INT", {"default": 0, "min": 0, "max": 100}),
                "id": (
                    "FLOAT",
                    {"default": 0, "min": 0, "max": 100, "description": "Leave at 0: diamond view cannot filter by it", "advanced": True},
                ),
                "approx_id": (
                    "FLOAT",
                    {"default": 0, "min": 0, "max": 100, "description": "Leave at 0: diamond view cannot filter by it", "advanced": True},
                ),
                "query_cover": (
                    "FLOAT",
                    {"default": 0, "min": 0, "max": 100, "description": "Leave at 0: diamond view cannot filter by it", "advanced": True},
                ),
                "subject_cover": (
                    "FLOAT",
                    {"default": 0, "min": 0, "max": 100, "description": "Leave at 0: diamond view cannot filter by it", "advanced": True},
                ),
                "include_lineage": (
                    "BOOLEAN",
                    {"default": False, "description": "No effect: a DAA file holds no taxonomy", "advanced": True},
                ),
                "forwardonly": ("BOOLEAN", {"default": False, "description": "Only show alignments of the forward strand"}),
            },
            "hidden": {"output": ("STRING", {})},
        }
