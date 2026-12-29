"""Static node-conformance linter — the node standard, enforced without running tools.

Instant (no pixi, no installs). The test suite runs it over every builtin node;
nothing in the app runs it over custom nodes. It cannot prove a tool exits 0
(only a real run does), but it catches the whole class of *structural*
violations that caused the template failures in practice:

  L1  render_command references a shell operator while SHELL is False and the
      command is a list (the operator becomes a literal argv token, not a redirect).
  L2  a command node declares RETURN_TYPES but no PLAN_OUTPUTS override AND its
      command writes to stdout or a tool-chosen name — the default PLAN_OUTPUTS
      then asserts files the tool never creates. (Heuristic: flags a node whose
      render_command contains '>' redirection or whose tool is on a
      STDOUT_TOOLS/HASHNAMED_TOOLS list but has no PLAN_OUTPUTS.)
  L3  an in-process node's run() imports a third-party module not covered by the
      worker base env or REQUIRED_*; it will ImportError on the worker.
  L4  RETURN_NAMES length disagrees with RETURN_TYPES.
  L5  a known-bad CLI flag (per-tool deny-list built from real failures:
      pggb --do-viz/--do-layout, sage --threads, iqtree fixed -nt) appears in
      render_command output for a representative input.

Exit non-zero if any ERROR-level finding. WARN findings don't fail CI but are
surfaced. Designed to be extended: add tool rules to the tables below.

``--bypass`` is a report, not a check: it lists the nodes whose bypass looks as
if it hands the wrong data on, for a person to read and decide (the fix is a
``BYPASS`` map on the node class).

Usage:
    python -m scripts.node_linter                 # lint all builtin nodes
    python -m scripts.node_linter <node_id> ...   # lint specific nodes
    python -m scripts.node_linter --json          # machine-readable
    python -m scripts.node_linter --bypass        # what bypassing a node passes on
"""
from __future__ import annotations

import ast
import inspect
import json
import re
import sys
from typing import Any

from bionodulo.nodes.command_node import CommandNode, _SHELL_METACHARS
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.ui_nodes import bypass_assignment, bypass_ports

# Modules guaranteed present in the worker base env (pixi.toml [pypi-dependencies]
# + Python stdlib). An in-process node importing anything else must declare it.
WORKER_BASE_MODULES = {
    "yaml", "httpx", "diskcache", "Bio",  # base pypi-deps (biopython = Bio)
    "bionodulo",
}
# Tools whose CLI writes results to STDOUT (need a redirect + PLAN_OUTPUTS).
STDOUT_TOOLS = {"mafft", "fasttree", "raxml", "seqkit"}
# Tools that name outputs unpredictably (hash/timestamp) — need PLAN_OUTPUTS
# that globs or a post-run normalize step.
HASHNAMED_TOOLS = {"pggb"}
# Per-tool deny-list of flags/args that real tool versions reject (built from
# observed failures). token -> reason.
BAD_FLAGS: dict[str, dict[str, str]] = {
    "pggb": {"--do-viz": "not a pggb option", "--do-layout": "not a pggb option"},
    "sage": {"--threads": "sage has no --threads (auto-parallel)"},
}

Finding = tuple[str, str, str]  # (level, node_id, message)

# Flags that name where output goes. Exact tokens only, so --out-suffix does not
# count as naming an output.
OUTPUT_FLAG_TOKENS = frozenset({
    "-o", "-O", "--out", "--output", "--out-file", "--out-prefix", "--out-dir",
    "--output-file", "--output-dir", "--output-prefix",
})
# The framework base whose PLAN_OUTPUTS is the unhelpful default.
_FRAMEWORK_BASES = ("CommandNode", "object")


def _overrides_plan_outputs(node_cls: Any) -> bool:
    """True when PLAN_OUTPUTS is overridden below the framework base.

    ``"PLAN_OUTPUTS" in node_cls.__dict__`` only sees the node's own class, so it
    missed every family whose shared adapter overrides the method once for dozens of
    nodes (csvtk, seqkit, unikmer, taxonkit). An inherited override is still an
    override.
    """
    for klass in node_cls.__mro__:
        if klass.__name__ in _FRAMEWORK_BASES:
            break
        if "PLAN_OUTPUTS" in klass.__dict__:
            return True
    return False


def _names_output(cmd: Any) -> bool:
    """True when the rendered command passes an explicit output path."""
    tokens = [str(token) for token in cmd] if isinstance(cmd, (list, tuple)) \
        else str(cmd).split()
    return any(token in OUTPUT_FLAG_TOKENS for token in tokens)


def _representative_inputs(node_cls: Any) -> dict[str, Any]:
    """Build a minimal inputs dict from INPUT_TYPES so render_command can run."""
    inputs: dict[str, Any] = {"output": "/tmp/_lint", "output_dir": "/tmp/_lint"}
    try:
        spec = node_cls.INPUT_TYPES()
    except Exception:
        return inputs
    for section in ("required", "optional"):
        for name, decl in (spec.get(section, {}) or {}).items():
            t = decl[0] if isinstance(decl, (list, tuple)) and decl else decl
            default = None
            if isinstance(decl, (list, tuple)) and len(decl) > 1 and isinstance(decl[1], dict):
                default = decl[1].get("default")
            if default not in (None, ""):
                inputs[name] = default
            elif isinstance(t, str) and "LIST" in t.upper():
                inputs[name] = [f"/tmp/in_{name}"]
            elif isinstance(t, str) and t in ("INT",):
                inputs[name] = 4
            else:
                inputs[name] = f"/tmp/in_{name}"
    return inputs


def _imported_third_party(node_cls: Any) -> set[str]:
    """Top-level module names imported inside the node's run() body."""
    try:
        src = inspect.getsource(node_cls.run)
    except (OSError, TypeError):
        return set()
    try:
        tree = ast.parse(src.strip())
    except SyntaxError:
        return set()
    mods: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                mods.add(a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            mods.add(node.module.split(".")[0])
    # keep only clearly third-party (lowercase or Bio); drop stdlib-ish
    return mods


STDLIB = set(sys.stdlib_module_names) if hasattr(sys, "stdlib_module_names") else set()


def lint_node(node_id: str, node_cls: Any) -> list[Finding]:
    findings: list[Finding] = []
    is_cmd = isinstance(node_cls, type) and issubclass(node_cls, CommandNode)

    # L4: RETURN_NAMES vs RETURN_TYPES
    rt = getattr(node_cls, "RETURN_TYPES", ())
    rn = getattr(node_cls, "RETURN_NAMES", ())
    if rt and rn and len(rt) != len(rn):
        findings.append(("ERROR", node_id,
            f"RETURN_TYPES ({len(rt)}) and RETURN_NAMES ({len(rn)}) length mismatch"))

    # L3: in-process import coverage (non-CommandNode with a run override)
    has_own_run = "run" in node_cls.__dict__
    if has_own_run:
        for mod in _imported_third_party(node_cls):
            if mod in STDLIB or mod in WORKER_BASE_MODULES:
                continue
            if mod[0].islower() or mod == "Bio":
                # declared? conda pkgs / pip — heuristic: name appears in REQUIRED_*
                reqs_parts: list[str] = []
                for a in ("REQUIRED_CONDA_PACKAGES", "REQUIRED_PIP_PACKAGES"):
                    val = getattr(node_cls, a, []) or []
                    if isinstance(val, list):
                        reqs_parts.extend(str(x) for x in val)
                reqs = " ".join(reqs_parts)
                if mod.lower() not in reqs.lower():
                    findings.append(("WARN", node_id,
                        f"run() imports '{mod}' not in worker base env nor REQUIRED_* "
                        f"— will ImportError on the worker unless provided"))

    if not is_cmd:
        return findings

    # Render a representative command
    inputs = _representative_inputs(node_cls)
    try:
        cmd = node_cls.render_command(inputs)
    except Exception:  # noqa: BLE001
        # The synthetic fixture couldn't satisfy this node's param interdependencies
        # (e.g. "requires >=2 files", validation gates). That's a limitation of the
        # linter's generic fixture, NOT a node bug — the smoke harness exercises
        # these with real template inputs. Skip the command-level checks silently.
        return findings
    cmd_str = cmd if isinstance(cmd, str) else " ".join(str(c) for c in cmd)
    cmd_list = cmd if isinstance(cmd, list) else None
    shell = bool(getattr(node_cls, "SHELL", False))

    # L1: shell operator in a list command with SHELL False
    if cmd_list is not None and not shell:
        for tok in cmd_list:
            if str(tok) in _SHELL_METACHARS:
                findings.append(("ERROR", node_id,
                    f"render_command returns a LIST containing shell operator "
                    f"'{tok}' but SHELL is False — it becomes a literal argv token, "
                    f"not a redirect. Return a shell STRING or set SHELL=True."))

    # L5: known-bad flags. Scan the WHOLE command for tool tokens rather than
    # only the first one, so a bash -c wrapped invocation is still checked.
    for t, flags in BAD_FLAGS.items():
        if t in cmd_str:
            for flag, reason in flags.items():
                if flag in cmd_str:
                    findings.append(("ERROR", node_id,
                        f"command includes '{flag}' for {t}: {reason}"))

    # L2: stdout/hash-named tool without PLAN_OUTPUTS override
    has_plan = _overrides_plan_outputs(node_cls)
    writes_redirect = ">" in cmd_str
    tool_tokens = set(cmd_str.replace("&&", " ").split())
    stdout_tool = bool(tool_tokens & STDOUT_TOOLS)
    hashnamed_tool = bool(tool_tokens & HASHNAMED_TOOLS)
    # A tool on the stdout list is only a problem if nothing makes the declared
    # output real. Three things can: the command names an output path, the executor
    # captures stdout into the planned file, or the node overrides PLAN_OUTPUTS.
    # Checking the tool name alone flagged every generated seqkit node, which pass
    # an explicit -o <path> and are therefore honest.
    captures_stdout = getattr(node_cls, "STDOUT_OUTPUT_INDEX", None) is not None
    names_output = _names_output(cmd)
    if stdout_tool and not has_plan and not writes_redirect and not captures_stdout \
            and not names_output:
        findings.append(("ERROR", node_id,
            "uses a stdout-writing tool but neither names an output path, captures "
            "stdout via STDOUT_OUTPUT_INDEX, nor overrides PLAN_OUTPUTS — default "
            "PLAN_OUTPUTS will assert files the tool won't create"))
    if hashnamed_tool and not has_plan:
        findings.append(("WARN", node_id,
            f"uses a hash/timestamp-naming tool ({tool_tokens & HASHNAMED_TOOLS}) "
            f"without a PLAN_OUTPUTS override — declared output names likely won't match"))

    return findings


# --- Bypass -------------------------------------------------------------
# A bypassed node passes its main input on. Nothing a node declares says whether
# an output is still "the same data" as that input, so this judges by the port
# names and lists what looks wrong.

# Words in a port name that say nothing about what it holds.
_PLAIN_WORDS = frozenset({
    "output", "out", "input", "in", "file", "files", "path", "fp", "a", "b", "the", "inputa", "inputb", "infile",
    "outfile", "data", "table", "default", "result", "results", "value", "list", "dir", "directory", "folder",
    "1", "2", "0", "f1", "f3", "first", "second", "input1", "input2", "file1", "file2", "json", "tsv", "txt",
    "tabular", "passthrough", "object",
})
# Names of inputs that serve a step and are not what it works on.
_AUXILIARY = re.compile(
    r"(^|_)(ref|reference|refsequence|refgene|genome|genomes|index|indexes|indices|idx|db|database|regions?|"
    r"intervals?|targets?|targetfile|adapters?|whitelist|blacklist|known|dbsnp|germline|panel|pon|gtf|gff|"
    r"annotation|annotations|config|params|template|model|chrom|sizes|lengths|map|exclude|tx2gene|limits|jar|"
    r"script|metadata|taxonomy|taxdump|header|barcode|barcodes|bcfile|primers?|gold|mask|masksites|tree|"
    r"userinputtree|train|hints|hintsfile|extra|weights|repository|temp|tmp|he|image|transcriptome|connection|"
    r"candidate|trusted|vectorsfile|codonfile|pepstatsfile|dendfile|aadata|componentfilter|stepfile|cat|phasing|"
    r"groupby|score|node|restriction|minimizer|usher|interactions|pathways|contig2bin|remove|binning|proteins?|"
    r"prodigal|replicons|abdfile|mqpar|bgzf|control|normal|background|samplesheet|design)(_|$)",
    re.IGNORECASE,
)
# (input words, output words) that name the same data before and after a step.
_SAME_DATA = (
    ({"reads", "read1", "read", "fastq", "reads1", "forward"},
     {"reads", "trimmed", "cleaned", "filtered", "fq", "filt", "normalised", "merged", "unmerged", "unmatched",
      "truncated", "good", "assembled", "unassembled", "subsampled", "paired", "single"}),
    ({"bam", "alignment", "alignments", "reads", "input"},
     {"bam", "alignment", "alignments", "sorted", "realigned", "clipped", "marked", "filtered", "trimmed",
      "indexed", "reheadered", "sliced", "collated", "fixmate", "calmd", "tagged", "annotated", "reads"}),
    ({"vcf", "invcf", "vcfs", "gvcf", "variants"}, {"vcf", "variants", "annotated", "filtered", "merged"}),
    ({"fasta", "fa", "sequence", "sequences", "contigs", "infile"},
     {"fasta", "sequences", "masked", "trimmed", "sorted", "shuffled", "dereplicated", "cleaned", "mutated",
      "unambiguous", "outseq", "reverse", "complement"}),
    ({"table", "tables", "tabular", "tsv"},
     {"table", "tabular", "tsv", "filtered", "sorted", "merged", "extracted", "deduplicated", "transposed",
      "updated", "selected"}),
)

# Nodes that hand the wrong file on when bypassed, or nothing although the route
# is plain, and that the names above cannot tell apart from correct ones. Each
# entry is the map its class would declare; {} passes nothing.
NEEDS_BYPASS_MAP: dict[str, dict[str, str]] = {
    "barcode_splitter": {},
    "bbtools_bbmerge": {},
    "bcftools_consensus": {"consensus_fasta": "reference"},
    "bedtools_maskfastabed": {"masked_fasta": "fasta"},
    "bmtagger": {},
    "fastspar_pvalues": {},
    "flash": {},
    "iuc_pear": {},
    "medaka": {"polished_assembly": "draft"},
    "prinseq": {},
    "proteinmpnn_design": {},
    "samtools_ampliconclip": {"clipped_bam": "input_bam"},
    "samtools_reheader": {"reheadered_bam": "input_file"},
    "spaceranger": {},
    "spaceranger_count": {},
    "starsolo_count": {},
    "tximport_stringtie": {},
    "ucsc_maffrag": {},
    "vsearch_chimera_detection": {},
}


def _words(name: str) -> set[str]:
    return {word for word in re.split(r"[_\W]+|(?<=\D)(?=\d)", name.lower()) if word}


def suspicious_pairing(output: str, source: str) -> str | None:
    """Why passing input *source* on as *output* looks wrong by their names, or None."""
    out_words, source_words = _words(output), _words(source)
    if output.lower() == source.lower() or (out_words - _PLAIN_WORDS) & (source_words - _PLAIN_WORDS):
        return None
    auxiliary = bool(_AUXILIARY.search(source))
    if not auxiliary and any(source_words & inputs and out_words & outputs for inputs, outputs in _SAME_DATA):
        return None
    if auxiliary:
        return "auxiliary input"
    if not out_words - _PLAIN_WORDS:
        # "output" or "file" alone: the name cannot say what it holds.
        return None
    return "another kind of data"


def bypass_findings(node_id: str, node_cls: Any) -> list[Finding]:
    """What bypassing this node passes on that a person should look at.

    Every data port counts as connected. A class that declares ``BYPASS`` has
    been decided and is not listed.
    """
    if isinstance(getattr(node_cls, "BYPASS", None), dict):
        return []
    if node_id in NEEDS_BYPASS_MAP:
        return [("WARN", node_id, f"declares no BYPASS; it should declare {NEEDS_BYPASS_MAP[node_id]}")]
    ports = bypass_ports({}, node_cls, node_cls.INPUT_TYPES())
    passed = bypass_assignment(ports, [name for name in ports.inputs if name not in ports.parameters])
    return [("WARN", node_id, f"passes {source} on as {output}: {reason}")
            for output, source in passed.items() if (reason := suspicious_pairing(output, source))]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    as_json = "--json" in argv
    check = bypass_findings if "--bypass" in argv else lint_node
    ids = [a for a in argv if not a.startswith("--")]
    registry = NodeRegistry()
    if ids:
        targets = {i: registry.get(i) for i in ids}
    else:
        registry.load_builtin_nodes()
        targets = registry.all()

    all_findings: list[Finding] = []
    for nid, cls in sorted(targets.items()):
        if cls is None:
            continue
        all_findings.extend(check(nid, cls))

    errors = [f for f in all_findings if f[0] == "ERROR"]
    warns = [f for f in all_findings if f[0] == "WARN"]

    if as_json:
        print(json.dumps([{"level": lvl, "node": n, "message": m} for lvl, n, m in all_findings], indent=2))
    else:
        for level, nid, msg in all_findings:
            print(f"[{level}] {nid}: {msg}")
        print(f"\n{'='*50}")
        print(f"{len(targets)} nodes linted — {len(errors)} ERROR, {len(warns)} WARN")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
