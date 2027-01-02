"""Focused metabat2 node contracts."""
# ruff: noqa: F403,F405
from __future__ import annotations

from bionodulo.nodes.builtin._wrapped_tool_utils import *

from bionodulo.nodes.builtin._variant_assembly_contracts import pin_contract
from bionodulo.nodes.command_node import only_runs_its_command

class MetaBAT2Node(CommandNode):
    """Bin metagenomic contigs with MetaBAT2."""

    LEGACY_NODE_ID = "metabat2"
    DISPLAY_NAME = "MetaBAT2"
    REQUIRED_CONDA_PACKAGES = ["metabat2"]
    CATEGORY = "metagenomics"
    DESCRIPTION = "Bin metagenome assemblies using MetaBAT2 abundance and tetranucleotide-frequency clustering."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "MetaBAT2",
        "MetaBAT 2",
        "metagenome binning",
        "metabat2 bins",
        "contig abundance binning",
    ]
    RETURN_TYPES = ("DIRECTORY", "TSV", "DIRECTORY", "FASTA", "FASTA", "FASTA", "TXT")
    RETURN_NAMES = ("bins", "bin_saveCls", "bin_onlyLabel", "lowDepth", "tooShort", "unbinned", "process_log")
    REQUIRED_EXECUTABLES = ["metabat2"]
    DOCUMENTATION_URL = "https://bitbucket.org/berkeleylab/metabat/src/master/"
    CITATION_DOIS = ["10.7717/peerj.7359"]
    CITATION_URLS = [f"{DOI_URL}10.7717/peerj.7359"]
    CITATION_TEXT = "MetaBAT 2: an adaptive binning algorithm for robust and efficient genome reconstruction from metagenome assemblies."
    VERSION = "2.18.23"
    CACHE_VERSION = "2.18.23-bins"
    SHELL = True

    EXTRA_OUTPUTS = ["lowDepth", "tooShort", "unbinned", "log"]
    UNBINNED_OUTPUTS = {"lowDepth", "tooShort", "unbinned"}

    @classmethod
    def _extra_outputs(cls, inputs: dict[str, Any]) -> list[str]:
        return _as_list(inputs.get("extra_outputs"))

    @classmethod
    def _base_coverage_depth(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("base_coverage_depth", "no") or "no")

    @staticmethod
    def _copy_bins(pattern: str, folder: str) -> str:
        """Make the bin folder after the tool ran and copy the numbered bins into it; MetaBAT2 may have made none."""
        target = shlex.quote(f"{folder}/")
        make = _shell_join(["mkdir", "-p", folder])
        return f'{make} && for bin in bins/{pattern}; do [ ! -e "$bin" ] || cp "$bin" {target} || exit 1; done'

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        out = _out(inputs)
        cmd = [
            "metabat2",
            "--inFile",
            str(inputs.get("inFile", "")),
            "--outFile",
            "bins/bin",
        ]
        if cls._base_coverage_depth(inputs) == "yes":
            if inputs.get("abdFile"):
                cmd.extend(["--abdFile", str(inputs.get("abdFile"))])
            elif inputs.get("cvExt"):
                cmd.extend(["--abdFile", str(inputs.get("cvExt")), "--cvExt"])
        cmd.extend(
            [
                "--minContig",
                str(inputs.get("minContig", 2500)),
                "--minSmallContig",
                str(inputs.get("minSmallContig", 1000)),
                "--maxP",
                str(inputs.get("maxP", 95)),
                "--minS",
                str(inputs.get("minS", 60)),
                "--maxEdges",
                str(inputs.get("maxEdges", 200)),
                "--pTNF",
                str(inputs.get("pTNF", 0)),
            ]
        )
        if inputs.get("noAdd"):
            cmd.append("--noAdd")
        cmd.extend(
            [
                "--minRecruitingSize",
                str(inputs.get("minRecruitingSize", 10)),
                "--minCV",
                str(inputs.get("minCV", 1.0)),
                "--minCVSum",
                str(inputs.get("minCVSum", 1.0)),
                "--seed",
                str(inputs.get("seed", 0)),
                "--minClsSize",
                str(inputs.get("minClsSize", 200000)),
                "--numThreads",
                f"${{GALAXY_SLOTS:-{inputs.get('threads', 4)}}}",
            ]
        )
        if inputs.get("onlyLabel"):
            cmd.append("--onlyLabel")
        if inputs.get("saveCls"):
            if inputs.get("fullHeader"):
                cmd.append("--fullHeader")
            cmd.extend(["--saveCls", "--noBinOut"])
        if cls.UNBINNED_OUTPUTS.intersection(cls._extra_outputs(inputs)):
            cmd.append("--unbinned")
        command = _shell_join(cmd).replace("'${GALAXY_SLOTS:-", "${GALAXY_SLOTS:-").replace("}'", "}") + " > process_log.txt"
        commands = [_shell_join(["mkdir", "-p", "bins", out]), command]
        extra_outputs = cls._extra_outputs(inputs)
        if "log" in extra_outputs:
            commands.append(_shell_join(["mv", "process_log.txt", f"{out}/process_log.txt"]))
        if inputs.get("saveCls") and not inputs.get("onlyLabel"):
            commands.append(_shell_join(["cp", "bins/bin.MemberMatrix.txt", f"{out}/bin.MemberMatrix.txt"]))
        elif inputs.get("onlyLabel"):
            commands.append(cls._copy_bins("bin.[0-9]*", f"{out}/bin_onlyLabel"))
        else:
            commands.append(cls._copy_bins("bin.[0-9]*.fa", f"{out}/bins"))
        for name, filename in [
            ("lowDepth", "bin.lowDepth.fa"),
            ("tooShort", "bin.tooShort.fa"),
            ("unbinned", "bin.unbinned.fa"),
        ]:
            if name in extra_outputs and not inputs.get("saveCls") and not inputs.get("onlyLabel"):
                commands.append(_shell_join(["cp", f"bins/{filename}", f"{out}/{filename}"]))
        return " && ".join(commands)

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        # Not the folders in it: cp -r would put the bins into a folder below them.
        out.mkdir(parents=True, exist_ok=True)
        outputs: list[Path]
        if inputs.get("saveCls") and not inputs.get("onlyLabel"):
            outputs = [out / "bin.MemberMatrix.txt"]
        elif inputs.get("onlyLabel"):
            outputs = [out / "bin_onlyLabel"]
        else:
            outputs = [out / "bins"]
            extra_outputs = cls._extra_outputs(inputs)
            for name, filename in [
                ("lowDepth", "bin.lowDepth.fa"),
                ("tooShort", "bin.tooShort.fa"),
                ("unbinned", "bin.unbinned.fa"),
            ]:
                if name in extra_outputs:
                    outputs.append(out / filename)
        if "log" in cls._extra_outputs(inputs):
            outputs.append(out / "process_log.txt")
        return outputs

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "inFile": ("FASTA", {"description": "FASTA or FASTA.GZ file containing contigs"}),
            },
            "optional": {
                "base_coverage_depth": ("STRING", {"default": "no", "options": ["no", "yes"], "description": "Use a base coverage depth file"}),
                "abdFile": ("TSV", {"default": "", "description": "Depth matrix with mean and variance of base coverage"}),
                "cvExt": ("TSV", {"default": "", "description": "Base coverage depth file without variance"}),
                "minContig": ("INT", {"default": 2500, "min": 1500}),
                "minSmallContig": ("INT", {"default": 1000, "min": 500}),
                "maxP": ("INT", {"default": 95, "min": 1, "max": 99}),
                "minS": ("INT", {"default": 60, "min": 2, "max": 99}),
                "maxEdges": ("INT", {"default": 200, "min": 1}),
                "pTNF": ("INT", {"default": 0, "min": 0, "max": 99}),
                "noAdd": ("BOOLEAN", {"default": False}),
                "minRecruitingSize": ("INT", {"default": 10, "min": 0}),
                "minCV": ("FLOAT", {"default": 1.0, "min": 0}),
                "minCVSum": ("FLOAT", {"default": 1.0, "min": 0}),
                "seed": ("INT", {"default": 0, "min": 0}),
                "minClsSize": ("INT", {"default": 200000, "min": 0}),
                "onlyLabel": ("BOOLEAN", {"default": False, "description": "Output only sequence labels"}),
                "saveCls": ("BOOLEAN", {"default": False, "description": "Save cluster memberships as matrix"}),
                "fullHeader": ("BOOLEAN", {"default": False, "description": "Preserve full FASTA headers when saving cluster matrix"}),
                "extra_outputs": ("STRING_LIST", {"default": [], "options": cls.EXTRA_OUTPUTS, "description": "Additional MetaBAT2 outputs. lowDepth needs a depth file; with onlyLabel or saveCls only log is returned"}),
                "threads": ("INT", {"default": 4, "min": 1, "max": 128, "display": "slider"}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not str(inputs.get("inFile", "")).strip():
            return "inFile is required"
        base = cls._base_coverage_depth(inputs)
        if base not in {"no", "yes"}:
            return "base_coverage_depth must be one of: no, yes"
        if base == "yes" and not str(inputs.get("abdFile", "")).strip() and not str(inputs.get("cvExt", "")).strip():
            return "abdFile or cvExt is required when base_coverage_depth is yes"
        if inputs.get("saveCls") and inputs.get("onlyLabel"):
            return "saveCls and onlyLabel cannot both be enabled"
        for output in cls._extra_outputs(inputs):
            if output not in cls.EXTRA_OUTPUTS:
                return "extra_outputs values must be one or more of: lowDepth, tooShort, unbinned, log"
        if (
            base == "no"
            and "lowDepth" in cls._extra_outputs(inputs)
            and not inputs.get("saveCls")
            and not inputs.get("onlyLabel")
        ):
            return "extra_outputs lowDepth needs a depth file: set base_coverage_depth to yes, or leave lowDepth out"
        integer_bounds = {
            "minContig": (1500, None),
            "minSmallContig": (500, None),
            "maxP": (1, 99),
            "minS": (2, 99),
            "maxEdges": (1, None),
            "pTNF": (0, 99),
            "minRecruitingSize": (0, None),
            "seed": (0, None),
            "minClsSize": (0, None),
            "threads": (1, None),
        }
        for name, (minimum, maximum) in integer_bounds.items():
            raw = inputs.get(name)
            if raw is None or str(raw) == "":
                continue
            try:
                value = int(raw)
            except (TypeError, ValueError):
                return f"{name} must be an integer"
            if value < minimum:
                return f"{name} must be >= {minimum}"
            if maximum is not None and value > maximum:
                return f"{name} must be between {minimum} and {maximum}"
        for name in ["minCV", "minCVSum"]:
            raw = inputs.get(name)
            if raw is None or str(raw) == "":
                continue
            try:
                value = float(raw)
            except (TypeError, ValueError):
                return f"{name} must be a number"
            if value < 0:
                return f"{name} must be >= 0"
        return super().VALIDATE_INPUTS(inputs)

class MetaBAT2JgiSummarizeBamContigDepthsNode(CommandNode):
    """Calculate contig depth matrices for MetaBAT2."""

    LEGACY_NODE_ID = "metabat2_jgi_summarize_bam_contig_depths"
    DISPLAY_NAME = "Calculate contig depths"
    REQUIRED_CONDA_PACKAGES = ["metabat2"]
    CATEGORY = "metagenomics"
    DESCRIPTION = "Calculate per-contig coverage depth matrices from one or more BAM files for MetaBAT2 binning."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "Calculate contig depths",
        "jgi_summarize_bam_contig_depths",
        "MetaBAT2 depth matrix",
        "contig coverage depth",
        "BAM contig depths",
    ]
    RETURN_TYPES = ("TSV", "FASTA", "TSV", "TSV", "TSV", "DIRECTORY")
    RETURN_NAMES = ("outputDepth", "outputPairedContigs", "outputGC", "outputReadStats", "outputKmers", "depthFiles")
    REQUIRED_EXECUTABLES = ["jgi_summarize_bam_contig_depths"]
    DOCUMENTATION_URL = "https://bitbucket.org/berkeleylab/metabat/src/master/"
    CITATION_DOIS = ["10.7717/peerj.7359"]
    CITATION_URLS = [f"{DOI_URL}10.7717/peerj.7359"]
    CITATION_TEXT = "MetaBAT 2: an adaptive binning algorithm for robust and efficient genome reconstruction from metagenome assemblies."
    VERSION = "2.18.23"
    CACHE_VERSION = "2.18.23-depth"

    MODE_TYPES = ["individual", "co"]

    @classmethod
    def _mode_type(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("mode_type", inputs.get("type", "")) or "")

    @classmethod
    def _bam_inputs(cls, inputs: dict[str, Any]) -> list[str]:
        if cls._mode_type(inputs) == "individual":
            return _as_list(inputs.get("bam_indiv_input"))
        return _as_list(inputs.get("bam_co_inputs"))

    @classmethod
    def _use_reference(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("use_reference", "no") or "no")

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        out = _out(inputs)
        bams = cls._bam_inputs(inputs)
        cmd = ["mkdir", "-p", out, "&&"]
        collect: list[str] = []
        if inputs.get("showDepth"):
            # The tool writes <bam>.depth beside each BAM, so it reads them through links in this step's folder.
            links = [f"{out}/bam/{number}/{Path(bam).name}" for number, bam in enumerate(bams, start=1)]
            cmd.extend(["mkdir", "-p", *(f"{out}/bam/{number}" for number in range(1, len(bams) + 1)), "&&"])
            # The folder of the depth files is made after the tool ran: planning makes the node's own and none below.
            collect.extend(["&&", "mkdir", "-p", f"{out}/per_base_depth"])
            for number, (bam, link) in enumerate(zip(bams, links, strict=True), start=1):
                cmd.extend(["ln", "-s", bam, link, "&&"])
                collect.extend(["&&", "mv", f"{link}.depth", f"{out}/per_base_depth/{number}_{Path(bam).name}.depth"])
            bams = links
        cmd += [
            "jgi_summarize_bam_contig_depths",
            "--outputDepth",
            f"{out}/outputDepth.tsv",
            "--percentIdentity",
            str(inputs.get("percentIdentity", 97)),
        ]
        if inputs.get("output_paired_contigs"):
            cmd.extend(["--pairedContigs", f"{out}/outputPairedContigs.tsv"])
        if inputs.get("noIntraDepthVariance"):
            cmd.append("--noIntraDepthVariance")
        if inputs.get("showDepth"):
            cmd.append("--showDepth")
        cmd.extend(["--minMapQual", str(inputs.get("minMapQual", 0))])
        cmd.extend(["--weightMapQual", str(inputs.get("weightMapQual", 0.0))])
        if inputs.get("includeEdgeBases"):
            cmd.append("--includeEdgeBases")
        cmd.extend(["--maxEdgeBases", str(inputs.get("maxEdgeBases", 75))])
        if cls._use_reference(inputs) == "yes":
            cmd.extend(["--referenceFasta", str(inputs.get("referenceFasta", ""))])
            cmd.extend(["--outputGC", f"{out}/outputGC.tsv"])
            cmd.extend(["--gcWindow", str(inputs.get("gcWindow", 100))])
            cmd.extend(["--outputReadStats", f"{out}/outputReadStats.tsv"])
            cmd.extend(["--outputKmers", f"{out}/outputKmers.tsv"])
        cmd.extend(["--shredLength", str(inputs.get("shredLength", 16000))])
        cmd.extend(["--shredDepth", str(inputs.get("shredDepth", 5))])
        cmd.extend(["--minContigLength", str(inputs.get("minContigLength", 1))])
        cmd.extend(["--minContigDepth", str(inputs.get("minContigDepth", 0.0))])
        cmd.extend(bams)
        cmd.extend(collect)
        return _shell_join(cmd)

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        outputs = [out / "outputDepth.tsv"]
        if inputs.get("output_paired_contigs"):
            outputs.append(out / "outputPairedContigs.tsv")
        if cls._use_reference(inputs) == "yes":
            outputs.extend([out / "outputGC.tsv", out / "outputReadStats.tsv", out / "outputKmers.tsv"])
        if inputs.get("showDepth"):
            outputs.append(out / "per_base_depth")
        return outputs

    @classmethod
    def MAP_PLANNED_OUTPUTS(cls, planned_paths: list[Path]) -> dict[str, Path]:
        return {"depthFiles" if path.name == "per_base_depth" else path.stem: path for path in planned_paths}

    @only_runs_its_command
    async def run(self, **kwargs: Any) -> Any:
        result = await super().run(**kwargs)
        if not isinstance(result, tuple):
            return result
        mapped = self.__class__.MAP_PLANNED_OUTPUTS([Path(path) for path in result])
        return {"outputs": {name: str(path) for name, path in mapped.items()}}

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "mode_type": ("STRING", {"options": cls.MODE_TYPES, "description": "Process one BAM or multiple BAM files together"}),
            },
            "optional": {
                "bam_indiv_input": ("BAM", {"default": "", "description": "BAM for individual mode"}),
                "bam_co_inputs": ("BAM", {"default": [], "multiple": True, "description": "BAM files for co-processing mode"}),
                "use_reference": ("STRING", {"default": "no", "options": ["no", "yes"], "description": "Use the reference genome for additional outputs"}),
                "reference_source": ("STRING", {"default": "cached", "options": ["cached", "history"], "advanced": True, "description": "Has no effect: the reference is always the file in referenceFasta"}),
                "referenceFasta": ("FASTA", {"default": "", "description": "Reference FASTA used for read mapping"}),
                "gcWindow": ("INT", {"default": 100, "min": 1, "description": "Sliding window size for GC calculations"}),
                "percentIdentity": ("INT", {"default": 97, "min": 0, "max": 100, "description": "Minimum end-to-end percent identity"}),
                "output_paired_contigs": ("BOOLEAN", {"default": False, "description": "Output a table of the contigs spanned by paired reads; needs paired reads with both mates mapped"}),
                "noIntraDepthVariance": ("BOOLEAN", {"default": False, "description": "Remove variance from mean depth"}),
                "showDepth": ("BOOLEAN", {"default": False, "description": "Output one per-base depth file per BAM; needs the depth variance or a reference"}),
                "minMapQual": ("INT", {"default": 0, "min": 0, "description": "Minimum mapping quality"}),
                "weightMapQual": ("FLOAT", {"default": 0.0, "min": 0, "description": "Weight per-base depth by mapping quality"}),
                "includeEdgeBases": ("BOOLEAN", {"default": False, "description": "Include edge bases when calculating depth"}),
                "maxEdgeBases": ("INT", {"default": 75, "min": 0, "description": "Maximum edge length for depth calculation"}),
                "shredLength": ("INT", {"default": 16000, "min": 1, "description": "Maximum shred length"}),
                "shredDepth": ("INT", {"default": 5, "min": 1, "description": "Depth for overlapping shreds"}),
                "minContigLength": ("INT", {"default": 1, "min": 1, "description": "Minimum contig length"}),
                "minContigDepth": ("FLOAT", {"default": 0.0, "min": 0, "description": "Minimum depth for breaking contigs"}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        mode_type = cls._mode_type(inputs)
        if mode_type not in cls.MODE_TYPES:
            return "mode_type must be one of: individual, co"
        if mode_type == "individual" and not str(inputs.get("bam_indiv_input", "")).strip():
            return "bam_indiv_input is required for individual mode"
        if mode_type == "co" and not _as_list(inputs.get("bam_co_inputs")):
            return "at least one BAM is required for co mode"
        use_reference = cls._use_reference(inputs)
        if use_reference not in {"no", "yes"}:
            return "use_reference must be one of: no, yes"
        if use_reference == "yes" and not str(inputs.get("referenceFasta", "")).strip():
            return "referenceFasta is required when use_reference is yes"
        if inputs.get("showDepth") and inputs.get("noIntraDepthVariance") and use_reference == "no":
            return "showDepth writes nothing together with noIntraDepthVariance unless a reference is used: turn one of the two off"
        for name, minimum, maximum in [
            ("percentIdentity", 0, 100),
            ("gcWindow", 1, None),
            ("minMapQual", 0, None),
            ("maxEdgeBases", 0, None),
            ("shredLength", 1, None),
            ("shredDepth", 1, None),
            ("minContigLength", 1, None),
        ]:
            raw = inputs.get(name)
            if raw is None or str(raw) == "":
                continue
            try:
                value = int(raw)
            except (TypeError, ValueError):
                return f"{name} must be an integer"
            if value < minimum:
                return f"{name} must be >= {minimum}"
            if maximum is not None and value > maximum:
                return f"{name} must be between {minimum} and {maximum}"
        for name in ["weightMapQual", "minContigDepth"]:
            raw = inputs.get(name)
            if raw is None or str(raw) == "":
                continue
            try:
                value = float(raw)
            except (TypeError, ValueError):
                return f"{name} must be a number"
            if value < 0:
                return f"{name} must be >= 0"
        return super().VALIDATE_INPUTS(inputs)

pin_contract(MetaBAT2Node)
pin_contract(MetaBAT2JgiSummarizeBamContigDepthsNode)

__all__ = ['MetaBAT2Node', 'MetaBAT2JgiSummarizeBamContigDepthsNode']
