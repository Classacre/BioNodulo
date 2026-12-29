"""Steps whose command joins files with `cat` must refuse a packed one (cp6-957),
and Cas-OFFinder must use the PAM it declares (cp6-958).

`cat` writes the packed bytes on, so the marker or the taxonomy would be the
bytes of the archive and the step would end green with a wrong result.
"""

from __future__ import annotations

import gzip
import inspect
from pathlib import Path

import pytest

from bionodulo.nodes.builtin.crispr_family.cas_offinder import CasOffinderNode
from bionodulo.nodes.builtin.krakentools_family.adapter import _MothurTaxonomyToKronaContract
from bionodulo.nodes.builtin.metaphlan_family.customize_database import CustomizeMetaPhlAnDatabaseNode


@pytest.fixture
def files(tmp_path: Path) -> tuple[Path, Path]:
    plain = tmp_path / "markers.fasta"
    plain.write_text(">a\nACGT\n", encoding="ascii")
    packed = tmp_path / "new_markers.fasta.gz"
    with gzip.open(packed, "wt") as handle:
        handle.write(">b\nTTTT\n")
    return plain, packed


def test_the_marker_step_refuses_a_packed_file_it_would_only_copy(files: tuple[Path, Path]) -> None:
    plain, packed = files
    for inputs in (
        {"marker_sequences": str(plain), "new_marker_sequences": str(packed)},
        {"marker_sequences": str(packed), "new_marker_sequences": str(plain)},
    ):
        with pytest.raises(ValueError) as refusal:
            CustomizeMetaPhlAnDatabaseNode.CHECK_FILES({"operation": "add_marker", **inputs})
        assert "cat does not read" in str(refusal.value)
        assert packed.name in str(refusal.value)


def test_the_marker_step_takes_plain_files_and_what_seqtk_reads(files: tuple[Path, Path]) -> None:
    plain, packed = files
    CustomizeMetaPhlAnDatabaseNode.CHECK_FILES(
        {"operation": "add_marker", "marker_sequences": str(plain), "new_marker_sequences": str(plain)}
    )
    # The other operations hand the file to seqtk, which unpacks it itself.
    CustomizeMetaPhlAnDatabaseNode.CHECK_FILES({"operation": "remove_marker", "marker_sequences": str(packed)})


def test_the_krona_step_refuses_a_packed_taxonomy(files: tuple[Path, Path]) -> None:
    plain, packed = files
    with pytest.raises(ValueError) as refusal:
        _MothurTaxonomyToKronaContract.CHECK_FILES({"inputfile": str(packed)})
    assert "cat does not read" in str(refusal.value)
    _MothurTaxonomyToKronaContract.CHECK_FILES({"inputfile": str(plain)})


def test_cas_offinder_falls_back_to_the_pam_it_declares() -> None:
    declared = CasOffinderNode.INPUT_TYPES()["optional"]["pam_sequence"][1]["default"]
    assert declared == "NGG"
    assert "NNG" not in inspect.getsource(CasOffinderNode)
