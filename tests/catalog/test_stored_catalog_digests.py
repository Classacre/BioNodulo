"""Recorded contract digests stay byte-identical.

Contract and environment digests are written into run evidence
(reports/oci-reference/app-e2e-auto-try-3.json) and into every exported
RO-Crate. The values below were computed from the stored OCI catalogue and from
the importers before the contract layer was slimmed; a change to any of them
breaks the link to that evidence, so it is never refreshed to make this pass.
The catalogue under reports/ is read, never written.
"""

from __future__ import annotations

import json
from pathlib import Path

from bionodulo.nodes.contract.compiler import parse_catalog_entry, validate_specs
from bionodulo.nodes.contract.cwl_oci import import_cwl_oci, import_cwl_oci_spec
from bionodulo.nodes.contract.environments import ExecutionPlatform
from bionodulo.nodes.registry import NodeRegistry

from .test_cwl_contract import import_cat
from .test_cwl_reference_contract import import_reference

STORED_CATALOG = Path(__file__).resolve().parents[2] / "reports" / "oci-reference" / "generated-app-catalog.json"

# machine id -> (contract digest, environment digest)
STORED_DIGESTS = {
    "generated_oci_bash_extract_fastq_bd95b0b7e4ad": (
        "sha256:85d6f0f49e5126c206007d06a01fec7d359e911b13676c5653fda7b8db89f6a4",
        "sha256:1688042ec9eac66a1dd40575a243a0a768bebc95fb31380010e14d4fc13c23f3",
    ),
    "generated_oci_bzip2_bzip2_compress_1436528d2fae": (
        "sha256:e1abd24b90e8ec4f18a65439eeb27f6656e3ccc210ec9b89c0da85dfb98fd5de",
        "sha256:3546dcd73b822242ac1db4753eab35597e17ab2a5cafb81ed8278553b5e33234",
    ),
    "generated_oci_cellranger_cellranger_aggr_6d17fcacb55b": (
        "sha256:ed5130c4f9937fa248f64fbef11e209d83dfa6ebcd7736d7a6ed79e666d14638",
        "sha256:bb6d55b525046732af1108f312014ebbd1d50400b986019105f7c54c56c44453",
    ),
    "generated_oci_cellranger_cellranger_arc_aggr_c4ae8b52f2a3": (
        "sha256:5061fc9cfe288c3fcebd5ecf272badfc139034895cf336eb35145da3866b3dd2",
        "sha256:61d258b57a230213bc065fd9831d924a77d1ba6f550f6baf5162cdc29d4945d3",
    ),
    "generated_oci_cellranger_cellranger_arc_count_b38e097d1261": (
        "sha256:d93cc2e828e673744a9b55d16aaad12f2975eed933eee08ccb2c1874c9762add",
        "sha256:58f5e90778716156276950e15611f12690b8e5abc6496de2afd95b95a0c065fc",
    ),
    "generated_oci_cellranger_cellranger_arc_mkref_f0eb8d889b6c": (
        "sha256:db315b00b32cbcb82520f243a5ec886c6ee61fbf80c421c952335c043bc43f49",
        "sha256:7768b46594f4412e12129adfd6f8b15a968ea54eddc41d9a7d2c5854cc40773f",
    ),
    "generated_oci_cellranger_cellranger_count_2ab13a731484": (
        "sha256:e8e518c5fd827d5357ec6c1401ab1f78f87f281c5eee69f726e4fb9788fa03d6",
        "sha256:b3b422bbc8e22b64887e214822443fb9d8728eede77d917c672829c9c9d98aa9",
    ),
    "generated_oci_cellranger_cellranger_mkref_e5d8b94c726f": (
        "sha256:1a3664535dc34c61442e502cab50a5552b0b7dca2c7aac4d5c44d97338d82c6a",
        "sha256:01110a09e3885e54b32eaee6819bb64f85c993ce49d593c5b4d0681961c3bfd4",
    ),
    "generated_oci_cellranger_cellranger_reanalyze_2bc139d74aed": (
        "sha256:c29945057e019834b115ba42daeccc5885ba61dd41d264a75aa09dda793e050c",
        "sha256:73a526010400487cb5ba3bc3b56d815422d9e3b20a0e06d121fc21409bdb6f83",
    ),
    "generated_oci_hal_halliftover_4836a4fe6b16": (
        "sha256:68bec9f6e28e3568e719e2f40dab5f6479f877cf9c771be5c2cb96c170bd53fb",
        "sha256:8eadb020b29499d52a97f50f267ecc277689c6274485730cde27e8e1240ec581",
    ),
    "generated_oci_haltools_halliftover_0fbcb38014e0": (
        "sha256:247366388f74371c3475b28f2dfd776b6ce0968dd564f77d62699ae48e98b0ba",
        "sha256:33db2959a1c0fbbe354a62fe8e04928f5f4cb8b9f253e76fd169d0789c8910a6",
    ),
    "generated_oci_pca_pca_27e1147d300e": (
        "sha256:a998456a5c4df70f1093cfae327aae7eebc192811c7ecb4109e258fe841659b1",
        "sha256:800921666906cbfdf41dfb9d46700af8e52b5028a47d3d1cbdfe019d197ac7ee",
    ),
    "generated_oci_rose_rose_f6b790bfc937": (
        "sha256:8f2c5c3e5b46ef8d812baa78c851147af06e23130c88e1b5d2751558297e37e2",
        "sha256:525bda9a19ca8986a972c3a0e178fc91e7e5102a08e291e928419ee78f311dfd",
    ),
    "generated_oci_tar_tar_compress_c6b8528ce55b": (
        "sha256:b9b56837d412e6e113f39c82cd13feb3372d33143b2f69c8472a62403d3c44c4",
        "sha256:e4b84a1f05e55e71b28667300fdb53f2ae11a4e0cf07fb8bac1814a75ec14735",
    ),
    "generated_oci_ucscuserapps_ucsc_bigwigtowig_ffd3fc056cb2": (
        "sha256:513791d094bd3f86e88f4658d185c2c154f5ce9a83bbe9e753be80c72745f6d9",
        "sha256:24aac5a7503847f0f77a32f526b08bfca2a1ff0379a046a06b4774caf7b1b905",
    ),
    # The node of the recorded end-to-end run (app-e2e-auto-try-3.json).
    "generated_oci_ucscuserapps_ucsc_fa_to_twobit_2f224b223bc5": (
        "sha256:7cc8c4e8a47ca218cc8e1383fde3aa61df7dd42fd1ee10445679b4153fa6bcea",
        "sha256:a88ae882883efb0d64fe48ce622a8908052b533359a020a14f757957d227069d",
    ),
}
STORED_CATALOG_DIGEST = "sha256:5d461437d9a2ed2ffb49a67cff6169c244ecbe0286f465218790838f3ba022e2"


def _stored_entries() -> list[object]:
    document = json.loads(STORED_CATALOG.read_text(encoding="utf-8"))
    entries = document["specs"]
    assert isinstance(entries, list)
    return entries


def test_every_stored_entry_still_carries_the_retired_empty_fields() -> None:
    # The migration in parse_catalog_entry exists for exactly this shape.
    for entry in _stored_entries():
        assert isinstance(entry, dict)
        assert entry["maturity"] is None
        assert entry["retained_evidence"] is None
        assert entry["evidence"] is None
        assert entry["secrets"] == []


def test_stored_catalog_entries_keep_their_recorded_digests() -> None:
    specs = [parse_catalog_entry(entry) for entry in _stored_entries()]
    recorded = {
        spec.identity.machine_id: (spec.contract_digest(), spec.environment.environment_digest())
        for spec in specs
        if spec.environment is not None
    }

    assert recorded == STORED_DIGESTS
    assert validate_specs(specs).catalog_digest == STORED_CATALOG_DIGEST


def test_the_registry_loads_the_stored_catalog_with_the_recorded_digests() -> None:
    registry = NodeRegistry.create_isolated()

    assert registry.load_declarative_catalog(STORED_CATALOG, allow_unverified=True) == len(STORED_DIGESTS)
    object_info = registry.object_info()
    for machine_id, (contract_digest, environment_digest) in STORED_DIGESTS.items():
        assert object_info[machine_id]["declarative_runtime"]["contract_digest"] == contract_digest
        node_class = registry.get(machine_id)
        assert node_class is not None
        assert node_class.ENVIRONMENT["digest"] == environment_digest


def _oci_spec():
    # The same inputs as the OCI runtime tests use.
    source = json.dumps({
        "cwlVersion": "v1.2", "class": "CommandLineTool", "baseCommand": "seqtool",
        "hints": [{"class": "DockerRequirement", "dockerPull": "example.org/lab/sequence:v1"}],
        "inputs": {}, "outputs": {"result": {"type": "File", "outputBinding": {"glob": "result.fa"}}},
    })
    contract = import_cwl_oci(
        source, source_uri="https://example.org/sequence.cwl",
        image_index="example.org/lab/sequence@sha256:" + "a" * 64,
        image_platform="example.org/lab/sequence@sha256:" + "a" * 64,
        platform=ExecutionPlatform.LINUX_AMD64,
    )
    return import_cwl_oci_spec(contract, node_id="seq_tool")


def test_each_importer_still_produces_its_recorded_digest() -> None:
    native = import_cat()
    reference = import_reference()
    oci = _oci_spec()

    assert native.contract_digest() == "sha256:440263504a2d9d202402db83f3d0a2b888443fc0c84532c5cee3460ff9506f37"
    assert reference.contract_digest() == "sha256:d3da9e7fb7f207ce8f719c9a4247e899c345d96fd832ee154138af61868bc32b"
    assert oci.contract_digest() == "sha256:8e51dc97693fdc7ea1fe948b37b674ebcd2be49ef7b44b103a4b197b447f46d2"
    assert native.environment is not None and reference.environment is not None and oci.environment is not None
    assert native.environment.environment_digest() == (
        "sha256:189fe3388b844f9c656ce0bcdb70eee1b8165112ef76d56ddcff9301226ce45d"
    )
    assert reference.environment.environment_digest() == (
        "sha256:73842470e59854af37222b782371cd37e826f3517623a2ead0c9de827e9bc57f"
    )
    assert oci.environment.environment_digest() == (
        "sha256:742b87333bc42e1900c0529b77de412d9cc0f710e4d86d18d4047531138fd0e8"
    )
