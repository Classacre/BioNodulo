"""Generated node files must match the manifest that produced them.

Why this exists: regenerating a family overwrites files in place, and a change to
the generator can silently alter them. On 2026-09-28 a template edit renamed every
node (``seqfu_head`` became ``head``) and nothing caught it, because a regenerated
file has no previous version to diff against. Hash comparison only works if you
thought to record hashes first.

The manifests under reports/node-expansion/ record the contract: the generated
node ids, ``flags_exposed`` or the ACD parameter lists, and the help-page SHA.
These tests compare the node modules and node_index.json with them, so a silent
rename, a dropped parameter or an unindexed node fails loudly.
"""
from __future__ import annotations

import importlib
import json
import zipfile
from pathlib import Path

import pytest

from scripts.generate_vcflib_nodes import parse_vcflib

REPO_ROOT = Path(__file__).resolve().parents[1]
MANIFESTS = REPO_ROOT / "reports" / "node-expansion"
NODE_INDEX = REPO_ROOT / "bionodulo" / "nodes" / "node_index.json"

# family directory -> manifest file, for the generated families.
FAMILY_MANIFESTS = {
    "csvtk_family": "csvtk-generated.json",
    "seqkit_family": "seqkit-generated.json",
    "seqfu_family": "seqfu-generated.json",
    "emboss_family": "emboss-generated.json",
    "unikmer_family": "unikmer-generated.json",
    "taxonkit_family": "taxonkit-generated.json",
    "vcflib_family": "vcflib-generated.json",
}
PACKAGE = "bionodulo.nodes.builtin"
# Scalar flag types. Anything else a node declares (FILE, FASTA, SEQUENCE,
# DIRECTORY, LIST variants) is a data port, not a command-line flag, so it never
# appears in a manifest's flag list.
FLAG_TYPES = {"INT", "FLOAT", "STRING", "BOOLEAN"}


def is_generator_port(name: str, decl) -> bool:
    """True for a port the generator injects rather than one the tool declares.

    Only the tabular delimiter qualifies, and it is recognised by its own shape:
    ``options ["tab", "comma"]`` with default ``"tab"``. Matching on the name alone
    wrongly excluded EMBOSS ``infoseq``, whose ACD file declares a real ``delimiter``
    parameter with default ``|``.
    """
    if name in ("output", "output_dir"):
        return True
    if name == "delimiter" and isinstance(decl, tuple) and len(decl) > 1 \
            and isinstance(decl[1], dict):
        return decl[1].get("options") == ["tab", "comma"]
    return False


def declared_parameters(node_cls) -> list[str]:
    spec = node_cls.INPUT_TYPES()
    names: list[str] = []
    for section in ("required", "optional"):
        for name, decl in (spec.get(section, {}) or {}).items():
            if is_generator_port(name, decl):
                continue
            declared = decl[0] if isinstance(decl, (list, tuple)) and decl else decl
            if isinstance(declared, (list, tuple)):
                continue  # a port accepting several types is a data port
            if str(declared).upper() not in FLAG_TYPES:
                continue
            names.append(name)
    return names


def expected_parameters(record: dict) -> list[str] | None:
    """Read the parameter list out of whichever manifest schema produced it.

    The cobra generator writes ``flags_exposed``; the ACD generator behind the
    EMBOSS family writes ``tunable_params`` and ``required_params`` instead. Return
    None when a record carries neither, so the caller reports it as unverifiable
    rather than as a mismatch.
    """
    if "flags_exposed" in record:
        names = [str(name) for name in record["flags_exposed"]]
    elif "tunable_params" in record or "required_params" in record:
        # The ACD schema lists file declarations alongside real flags, in
        # required_params. It also lists the file ports and the graph outputs
        # separately, so subtract them. Graph outputs are not tunable parameters:
        # the generated node drives them through its own -graph/-goutfile pair.
        # A parameter the ACD declares as text although the program opens a file
        # at it is a file port of the node (emboss_corrections: reads_a_file), so
        # it is no longer one of the node's flag parameters either.
        ports = {str(p) for p in record.get("input_files", [])} | \
            {str(p) for p in record.get("output_files", [])} | \
            {str(p) for p in record.get("graphs", [])} | \
            {str(p) for p in record.get("text_params_read_as_files", [])}
        names = [str(name) for name in
                 list(record.get("tunable_params", [])) +
                 list(record.get("required_params", []))
                 if str(name) not in ports]
    else:
        return None
    # The flag the node uses to name its output is consumed by the output mechanism
    # rather than exposed as a parameter, so it is not expected in INPUT_TYPES. The
    # same goes for a flag promoted to the node's input port.
    consumed = {str(record.get("output_flag") or ""), str(record.get("input_flag") or "")}
    consumed = {name.lstrip("-").replace("-", "_") for name in consumed if name.strip("-")}
    if consumed:
        names = [name for name in names if name.replace("-", "_") not in consumed]
    # A tool flag whose name collides with one of the generator's own ports is
    # renamed in the node; the manifest records the mapping.
    renamed = {str(k): str(v) for k, v in (record.get("flags_renamed") or {}).items()}
    return [renamed.get(name, name).replace("-", "_") for name in names]


def manifest_problems(manifest_dir: Path) -> tuple[int, list[str]]:
    """Return (generated nodes checked, problems) for every family manifest."""
    problems: list[str] = []
    checked = 0
    for family, filename in sorted(FAMILY_MANIFESTS.items()):
        path = manifest_dir / filename
        if not path.is_file():
            problems.append(f"missing family manifest: {path}")
            continue
        manifest = json.loads(path.read_text(encoding="utf-8"))
        for record in manifest.get("records", []):
            if record.get("status") != "generated":
                continue
            node_id = record["node_id"]
            module = f"{PACKAGE}.{family}.{node_id}"
            try:
                imported = importlib.import_module(module)
            except ModuleNotFoundError:
                problems.append(f"{node_id}: manifest lists it but {module} does not exist")
                continue
            # One node class per module, named after the module.
            classes = [obj for name, obj in vars(imported).items()
                       if isinstance(obj, type) and obj.__module__ == module
                       and hasattr(obj, "NODE_ID")]
            if len(classes) != 1:
                problems.append(f"{node_id}: module defines {len(classes)} node classes")
                continue
            node_cls = classes[0]
            checked += 1
            if node_cls.NODE_ID != node_id:
                problems.append(
                    f"{node_id}: NODE_ID on disk is {node_cls.NODE_ID!r} "
                    f"(manifest says {node_id!r})")
            expected = expected_parameters(record)
            if expected is None:
                problems.append(f"{node_id}: manifest has no parameter contract to verify")
                continue
            actual = declared_parameters(node_cls)
            missing = [n for n in expected if n not in actual]
            extra = [n for n in actual if n not in expected]
            if missing:
                problems.append(f"{node_id}: parameters missing vs manifest: {missing}")
            if extra:
                problems.append(f"{node_id}: parameters not in manifest: {extra}")
    if checked == 0:
        problems.append("no generated nodes were checked")
    return checked, problems


def _manifest(family: str) -> dict:
    return json.loads((MANIFESTS / FAMILY_MANIFESTS[family]).read_text(encoding="utf-8"))


def test_every_generated_node_agrees_with_its_manifest() -> None:
    checked, problems = manifest_problems(MANIFESTS)

    assert problems == []
    assert checked > 0


def test_incomplete_manifest_directory_is_reported(tmp_path: Path) -> None:
    manifest_dir = tmp_path / "partial-manifests"
    manifest_dir.mkdir()
    (manifest_dir / "csvtk-generated.json").write_text(
        json.dumps({"records": []}), encoding="utf-8"
    )

    checked, problems = manifest_problems(manifest_dir)

    assert checked == 0
    assert any(problem.startswith("missing family manifest:") and problem.endswith("seqkit-generated.json")
               for problem in problems)
    assert "no generated nodes were checked" in problems


@pytest.mark.parametrize("family", sorted(FAMILY_MANIFESTS))
def test_generated_node_ids_are_indexed_in_their_family(family: str) -> None:
    """The manifest's id list is the record of a family; the index must ship exactly it."""
    manifest = _manifest(family)
    index = json.loads(NODE_INDEX.read_text(encoding="utf-8"))
    generated = sorted(record["node_id"] for record in manifest["records"]
                       if record.get("status") == "generated")

    assert manifest["generated_node_ids"] == generated
    assert {node_id: index.get(node_id) for node_id in generated} == {
        node_id: f"{PACKAGE}.{family}.{node_id}" for node_id in generated
    }


def test_bgziptabix_wrapper_is_excluded_until_its_contract_is_known() -> None:
    manifest = _manifest("vcflib_family")
    record = next(record for record in manifest["records"]
                  if record.get("tool") == "bgziptabix")
    assert record["status"] == "skipped_unsupported_shell_wrapper"
    assert "vcflib_bgziptabix" not in manifest["generated_node_ids"]
    assert "vcflib_bgziptabix" not in json.loads(NODE_INDEX.read_text(encoding="utf-8"))
    assert not (REPO_ROOT / "bionodulo/nodes/builtin/vcflib_family/vcflib_bgziptabix.py").exists()


def test_csvtk_version_is_excluded_as_non_data_command() -> None:
    manifest = _manifest("csvtk_family")
    record = next(record for record in manifest["records"]
                  if record.get("subcommand") == "version")
    assert record["status"] == "skipped_non_data_command"
    assert "csvtk_version" not in manifest["generated_node_ids"]
    assert "csvtk_version" not in json.loads(NODE_INDEX.read_text(encoding="utf-8"))
    assert not (REPO_ROOT / "bionodulo/nodes/builtin/csvtk_family/csvtk_version.py").exists()


def test_generated_nodes_have_source_descriptions_not_help_banners() -> None:
    records = []
    for path in MANIFESTS.glob("*-generated.json"):
        manifest = json.loads(path.read_text(encoding="utf-8"))
        records.extend(record for record in manifest["records"]
                       if record.get("status") == "generated")
    assert len(records) == 373
    for record in records:
        description = record.get("description", record.get("documentation", "")).strip()
        assert description, record["node_id"]
        assert not description.lower().startswith(("usage:", "options:", "version:",
                                                   "warning:", "this is a")), record["node_id"]
    by_id = {record["node_id"]: record for record in records}
    assert by_id["vcflib_vcfallelicprimitives"]["description"].startswith(
        "Realign reference and alternate alleles"
    )
    # The page of vcfld has its usage line under the heading of the description.
    with zipfile.ZipFile(MANIFESTS / "generator-inputs.zip") as archive:
        page = archive.read("artifacts/vcflib-help/vcfld.txt").decode("utf-8", "replace")
    assert parse_vcflib(page)[0]["description"] == "Compute LD"
