"""``seqfu trim``: Trim and quality-filter FASTQ reads.

Generated from the tool's own --help output in the pinned seqfu seqfu 1.28.0 image.
Help page SHA-256: 907e6fdb49000b2da943d1386a87bcdce102866c89e484ccf0ba78cc18a54f97

Generation is not admission: this node renders a command but has no real queued
run or independent oracle, so it is a contract, not a verified operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bionodulo.core.paths import step_path_refusal
from bionodulo.nodes.builtin._generated_inputs import ExtraFiles, input_refusal

from .adapter import SeqfuBase


class SeqfuTrimNode(ExtraFiles, SeqfuBase):
    """Trim and quality-filter FASTQ reads"""

    NODE_ID = 'seqfu_trim'
    DISPLAY_NAME = 'seqfu trim'
    SUBCOMMAND = 'trim'
    DESCRIPTION = 'Trim and quality-filter FASTQ reads'
    SEARCH_ALIASES = ['seqfu', 'trim']
    RETURN_TYPES = ("FILE", "FILE", "FASTQ", "FASTQ")
    RETURN_NAMES = ("output", "stats_json", "output_r1", "output_r2")
    OUTPUT_FILENAMES = ('seqfu_trim.out', 'seqfu_trim.stats_json', 'seqfu_trim.output_r1', 'seqfu_trim.output_r2')
    STDOUT_OUTPUT_INDEX = 0
    CACHE_VERSION = '1.28.0-stats'
    EXTRA_FILES = ('stats_json',)
    INPUT_RULES = (('any_of', 'input', 'r1'), ('only_one', 'input', 'r1'), ('needs', 'r2', 'r1'))
    DOCUMENTATION_URL = 'https://telatin.github.io/seqfu2/'
    REQUIRED_EXECUTABLES = ['seqfu']
    REQUIRED_CONDA_PACKAGES = ['seqfu']

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {


            },
            "optional": {
                "input": ('FILE', {'description': 'Input FASTQ file of single-end reads; the records of a FASTA file are all left out. Leave it empty when r1 is given'}),
                "r1": ('STRING', {'description': 'Forward reads of a pair, given instead of input. Give the full path of the file.', 'default': ''}),
                "r2": ('STRING', {'description': 'Reverse reads of the pair; when empty it is looked for beside r1. Give the full path of the file.', 'default': ''}),
                "for_tag": ('STRING', {'description': 'Pattern for R1 files', 'default': 'auto'}),
                "rev_tag": ('STRING', {'description': 'Pattern for R2 files', 'default': 'auto'}),
                "r1_suffix": ('STRING', {'description': 'End of the name of the trimmed forward reads file of a pair', 'default': '_R1.fastq'}),
                "r2_suffix": ('STRING', {'description': 'End of the name of the trimmed reverse reads file of a pair', 'default': '_R2.fastq'}),
                "compress": ('BOOLEAN', {'description': 'Compress output with gzip. No effect: seqfu trim writes uncompressed files.', 'default': False}),
                "trim_front": ('STRING', {'description': "Trim N bases from 5' end", 'default': '0'}),
                "trim_tail": ('STRING', {'description': "Trim N bases from 3' end", 'default': '0'}),
                "cut_front": ('BOOLEAN', {'description': "Trim from the 5' end with a sliding window. It turns the 3' trimming off unless cut_tail is ticked too", 'default': False}),
                "cut_front_window": ('STRING', {'description': 'Window size for cut-front', 'default': '4'}),
                "cut_front_qual": ('STRING', {'description': 'Quality threshold for cut-front', 'default': '20'}),
                "cut_tail": ('BOOLEAN', {'description': "Trim from the 3' end with a sliding window. This is done even when not ticked, unless cut_front or cut_right is ticked", 'default': False}),
                "cut_tail_window": ('STRING', {'description': 'Window size for cut-tail', 'default': '4'}),
                "cut_tail_qual": ('STRING', {'description': 'Quality threshold for cut-tail', 'default': '20'}),
                "cut_right": ('BOOLEAN', {'description': 'Enable right-side sliding window (precedence over cut-tail)', 'default': False}),
                "cut_right_window": ('STRING', {'description': 'Window size for cut-right', 'default': '4'}),
                "cut_right_qual": ('STRING', {'description': 'Quality threshold for cut-right', 'default': '20'}),
                "disable_quality": ('BOOLEAN', {'description': 'Disable quality filtering', 'default': False}),
                "qualified_qual": ('STRING', {'description': 'Base is qualified if quality >= N', 'default': '15'}),
                "unqualified_percent": ('STRING', {'description': 'Max % of unqualified bases', 'default': '40.0'}),
                "avg_qual": ('STRING', {'description': 'Minimum average quality (0=disabled)', 'default': '0'}),
                "n_base_limit": ('STRING', {'description': 'Max number of N bases', 'default': '5'}),
                "min_length": ('STRING', {'description': 'Minimum read length', 'default': '15'}),
                "max_length": ('STRING', {'description': 'Maximum read length (0=unlimited)', 'default': '0'}),
                "complexity": ('BOOLEAN', {'description': 'Enable low complexity filter', 'default': False}),
                "complexity_threshold": ('FLOAT', {'description': 'Min complexity ratio', 'default': 0.3}),
                "threads": ('STRING', {'description': 'Number of threads', 'default': '1'}),
                "batch_size": ('STRING', {'description': 'Reads per batch for threading', 'default': '10000'}),
                "offset": ('STRING', {'description': 'Quality offset of the sliding windows; the quality filters always read Phred+33', 'default': '33'}),
                "preset": ('STRING', {'description': 'Preset that overrides other inputs. strict: cut_right instead of cut_tail, min_length 50, avg_qual 25. lenient: cut_tail instead of cut_right, min_length 30, no quality filter', 'default': '', 'options': ['', 'strict', 'lenient']}),
                "stats_json": ('STRING', {'description': "Write detailed statistics to this JSON file, returned as the output 'stats_json'", 'default': ''}),
            },
            "hidden": {"output": ("STRING", {})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        # The help says seqfu writes a file or folder here: a name inside the step's
        # own folder, never the folder itself.
        for name in ('stats_json',):
            value = inputs.get(name)
            if value in (None, ""):
                continue
            refusal = step_path_refusal(name, str(value))
            if refusal is not None:
                return refusal
        # The end of an output file name, which must not carry the name into another folder.
        for name in ('r1_suffix', 'r2_suffix'):
            suffix = str(inputs.get(name) or "")
            if any(character in "/\\:" or not character.isprintable() for character in suffix):
                return (
                    f"Input '{name}' is the end of an output file name and must not hold a path "
                    "separator, ':' or a control character"
                )
        refusal = input_refusal(cls, inputs)
        if refusal is not None:
            return refusal
        sizes = ("cut_front_window", "cut_tail_window", "cut_right_window", "threads", "batch_size")
        counts = ("trim_front", "trim_tail", "cut_front_qual", "cut_tail_qual", "cut_right_qual", "qualified_qual",
                  "avg_qual", "n_base_limit", "min_length", "max_length", "offset")
        for name in (*sizes, *counts):
            value = inputs.get(name)
            if value in (None, ""):
                continue
            text, least = str(value), 1 if name in sizes else 0
            if not (text.isascii() and text.isdigit()) or int(text) < least:
                return f"Input '{name}' is {text!r}; use a whole number of {least} or more"
        percent = str(inputs.get("unqualified_percent") or "40.0")
        if not (percent.isascii() and percent.replace(".", "", 1).isdigit()):
            return f"Input 'unqualified_percent' is {percent!r}; use a number of 0 or more, such as 40"
        preset = inputs.get("preset")
        filtering = preset == "strict" or int(inputs.get("avg_qual") or 0) > 0 or (
            preset != "lenient" and not inputs.get("disable_quality"))
        offset = int(inputs.get("offset") or 33)
        if offset != 33 and filtering:
            return (
                f"Input 'offset' is {offset}, but the quality filters of seqfu trim 1.28.0 always read Phred+33; "
                "set disable_quality and leave avg_qual at 0 and preset empty, or convert the reads to Phred+33"
            )
        if inputs.get("r1"):
            ends = {name: str(inputs.get(name) or default)
                    for name, default in (("r1_suffix", "_R1.fastq"), ("r2_suffix", "_R2.fastq"))}
            if ends["r1_suffix"] == ends["r2_suffix"]:
                return "Inputs r1_suffix and r2_suffix must differ, or both reads go into one file"
            for name, end in ends.items():
                if end.lower().endswith((".gz", ".bz2", ".xz", ".zst")):
                    return (f"Input '{name}' is {end!r}, but seqfu trim writes uncompressed files; "
                            "use an ending such as .fastq")
        return True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        output_dir = Path(str(inputs.get("output", inputs.get("output_dir", "."))))
        command = ['seqfu', cls.SUBCOMMAND]
        # Required flags must be rendered too. Iterating only "optional" silently
        # dropped every empirically-required flag (csvtk mutate --name and friends).
        declared_types = cls.INPUT_TYPES()
        for category in ("required", "optional"):
            for name, spec in declared_types.get(category, {}).items():
                if name in ('input', 'compress', 'stats_json'):
                    continue
                value = inputs.get(name)
                if value in (None, ""):
                    continue
                declared = spec[0] if isinstance(spec, (list, tuple)) else spec
                default = spec[1].get("default") if isinstance(spec, tuple) and len(spec) > 1 else None
                token = getattr(cls, "FLAG_TOKENS", {}).get(name) or f"--{name.replace('_', '-')}"
                if declared == "BOOLEAN":
                    if bool(value):
                        command.append(token)
                    continue
                if value == default:
                    continue
                command.extend([token, str(value)])
        if inputs.get('stats_json'):
            command.extend(['--stats-json', str(output_dir / str(inputs['stats_json']))])
        if inputs.get("r1"):
            command.extend(["--output", str(output_dir / "trimmed")])
        if inputs.get('input'):
            command.append(str(inputs.get('input', "")))
        return command

    @classmethod
    def OTHER_FILES_READ(cls, inputs: dict[str, Any]) -> list[str]:
        # Without r2 the tool takes the file beside r1 whose name holds the tag of the reverse reads.
        first = Path(str(inputs.get("r1") or "").strip())
        if not first.name or inputs.get("r2"):
            return []
        tags = [(str(inputs.get("for_tag") or "auto"), str(inputs.get("rev_tag") or "auto"))]
        if "auto" in tags[0]:
            tags = [("_R1_", "_R2_"), ("_R1.", "_R2."), ("_1.", "_2.")]
        return [str(first.with_name(first.name.replace(*pair))) for pair in tags]

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        planned = super().PLAN_OUTPUTS(inputs, output_dir)
        # The tool names the two files of a pair itself: the base it is given, then the suffix.
        base = planned[0].parent / "trimmed"
        planned[-2] = Path(f"{base}{inputs.get('r1_suffix') or '_R1.fastq'}")
        planned[-1] = Path(f"{base}{inputs.get('r2_suffix') or '_R2.fastq'}")
        return planned

    @classmethod
    def REQUIRED_OUTPUT_PATHS(cls, inputs: dict[str, Any], outputs: list[Path]) -> list[Path]:
        named = dict(zip(cls.RETURN_NAMES, outputs, strict=True))
        return [named[name] for name in (("output_r1", "output_r2") if inputs.get("r1") else ("output",))]

    async def run(self, **kwargs: Any) -> dict[str, Any]:
        result = await super().run(**kwargs)
        made = {name: path for name, path in result["outputs"].items() if Path(path).exists()}
        # A paired run writes nothing to its standard output, which is captured as 'output'.
        if kwargs.get("r1") and "output" in made and not Path(made["output"]).stat().st_size:
            del made["output"]
        return {"outputs": made}
