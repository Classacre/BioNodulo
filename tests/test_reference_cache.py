"""Reference-data cache (perf §15 #3) — id determinism, opt-in, graceful fallback.

What each step puts into its id, and what the store hands back, is tested in
tests/execution/test_reference_cache_identity.py.
"""
from bionodulo.execution import reference_cache as rc
from bionodulo.nodes.base import BaseNode
from bionodulo.nodes.builtin.alignment_family.star_index import STARIndexNode


def _clear(monkeypatch):
    for k in ("REFERENCE_CACHE_BUCKET", "REFERENCE_CACHE_PREFIX", "REFERENCE_LOCAL_DIR"):
        monkeypatch.delenv(k, raising=False)


def test_disabled_by_default(monkeypatch):
    _clear(monkeypatch)
    assert rc.cache_enabled() is False


def test_enabled_with_bucket(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("REFERENCE_CACHE_BUCKET", "bn-refs")
    assert rc.cache_enabled() is True


def _files(folder):
    genome, genes = folder / "genome.fa", folder / "genes.gtf"
    genome.write_bytes(b"ACGT" * 10)
    genes.write_bytes(b"chr1")
    return genome, genes


def test_ref_id_is_content_addressed(tmp_path):
    genome, genes = _files(tmp_path)
    settings = {"sa": 14, "overhang": 100}
    a = rc.compute_ref_id("star", [genome, genes], "2.7", settings)
    b = rc.compute_ref_id("star", [genome, genes], "2.7", dict(reversed(settings.items())))
    genome.write_bytes(b"ACGN" * 10)
    c = rc.compute_ref_id("star", [genome, genes], "2.7", settings)
    assert a == b          # same inputs → shared cache key across all users
    assert a != c          # any change → new key
    assert a.startswith("star-")


def test_star_node_opts_in(tmp_path):
    genome, genes = _files(tmp_path)
    inputs = {"reference": str(genome), "gtf": str(genes), "sjdb_overhang": 100}
    rid = STARIndexNode.reference_cache_id(inputs, "2.7.11b")
    assert rid and rid.startswith("star-")
    # params change the id (a different index is a different cache entry)
    rid2 = STARIndexNode.reference_cache_id({**inputs, "sjdb_overhang": 75}, "2.7.11b")
    assert rid != rid2


def test_base_node_does_not_opt_in():
    # nodes that don't build references return None → normal execution
    assert BaseNode.reference_cache_id.__func__(BaseNode, {}, "1.0") is None


def test_stage_and_publish_noop_when_disabled(monkeypatch, tmp_path):
    _clear(monkeypatch)
    assert rc.stage("star-abc") is None      # no network, no error
    rc.publish("star-abc", tmp_path)          # no exception = pass
