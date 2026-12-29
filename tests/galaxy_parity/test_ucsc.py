from __future__ import annotations

from pathlib import Path

from tests.galaxy_parity._helpers import _assert_staged_ucsc_command, _node_class
from tests.support.builtin_registry import shared_builtin_registry
from tests.support.paths import posix_command


def test_ucsc_chainswap_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["ucsc_chainswap"]

    assert info["display_name"] == "chainSwap"
    assert info["category"] == "genomics"
    assert info["description"] == "Swap target and query sequences in a UCSC chain alignment file."
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["out"]
    assert info["required_executables"] == ["chainSwap"]
    assert info["required_conda_packages"] == ["ucsc-chainswap"]
    assert info["documentation_url"] == "https://genome.ucsc.edu/goldenPath/help/chain.html"
    assert info["citation_dois"] == ["10.1093/bib/bbs038"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bib/bbs038"]
    assert "UCSC genome browser" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "UCSC Genome Browser Utilities" in info["search_aliases"]
    assert info["input"]["required"]["in_chain"][0] == "FILE"


def test_ucsc_chainswap_renders_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("ucsc_chainswap")

    assert node_class.render_command(
        {
            "in_chain": "query target.chain",
            "output": "/work/ucsc_chainswap",
        }
    ) == "chainSwap 'query target.chain' /work/ucsc_chainswap/out.chain"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ucsc_chainswap" / "out.chain",
    ]


def test_ucsc_chainswap_validates_required_input() -> None:
    node_class = _node_class("ucsc_chainswap")

    assert node_class.VALIDATE_INPUTS({}) == "in_chain is required"
    assert node_class.VALIDATE_INPUTS({"in_chain": "example.chain"}) is True


def test_ucsc_chainsort_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["ucsc_chainsort"]

    assert info["display_name"] == "chainSort"
    assert info["category"] == "genomics"
    assert info["description"] == "Sort UCSC chain alignment records by score, target start, or query start."
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["out"]
    assert info["required_executables"] == ["chainSort"]
    assert info["required_conda_packages"] == ["ucsc-chainsort"]
    assert info["documentation_url"] == "https://genome.ucsc.edu/goldenPath/help/chain.html"
    assert info["citation_dois"] == ["10.1093/bib/bbs038"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bib/bbs038"]
    assert "UCSC genome browser" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "UCSC Genome Browser Utilities" in info["search_aliases"]
    assert info["input"]["required"]["in_chain"][0] == "FILE"
    assert info["input"]["optional"]["sort_by"][1]["default"] == ""
    assert info["input"]["optional"]["sort_by"][1]["options"] == ["", "-target", "-query"]


def test_ucsc_chainsort_renders_default_and_query_sort_commands(tmp_path: Path) -> None:
    node_class = _node_class("ucsc_chainsort")

    assert node_class.render_command(
        {
            "in_chain": "input chain.chain",
            "output": "/work/ucsc_chainsort",
        }
    ) == "chainSort 'input chain.chain' /work/ucsc_chainsort/out.chain"
    assert node_class.render_command(
        {
            "in_chain": "input chain.chain",
            "sort_by": "-query",
            "output": "/work/ucsc_chainsort",
        }
    ) == "chainSort 'input chain.chain' -query /work/ucsc_chainsort/out.chain"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ucsc_chainsort" / "out.chain",
    ]


def test_ucsc_chainsort_validates_required_input_and_sort_mode() -> None:
    node_class = _node_class("ucsc_chainsort")

    assert node_class.VALIDATE_INPUTS({}) == "in_chain is required"
    assert node_class.VALIDATE_INPUTS({"in_chain": "example.chain", "sort_by": "-bad"}) == (
        "sort_by must be one of: , -target, -query"
    )
    assert node_class.VALIDATE_INPUTS({"in_chain": "example.chain", "sort_by": "-target"}) is True


def test_ucsc_netsyntenic_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["ucsc_netsyntenic"]

    assert info["display_name"] == "netSyntenic"
    assert info["category"] == "genomics"
    assert info["description"] == "Add synteny information to a UCSC net alignment file."
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["out"]
    assert info["required_executables"] == ["netSyntenic"]
    assert info["required_conda_packages"] == ["ucsc-netsyntenic"]
    assert info["documentation_url"] == "https://genome.ucsc.edu/goldenPath/help/net.html"
    assert info["citation_dois"] == ["10.1093/bib/bbs038"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bib/bbs038"]
    assert "UCSC genome browser" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "UCSC Genome Browser Utilities" in info["search_aliases"]
    assert info["input"]["required"]["in_net"][0] == "FILE"


def test_ucsc_netsyntenic_renders_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("ucsc_netsyntenic")

    assert node_class.render_command(
        {
            "in_net": "human mouse.ucsc.net",
            "output": "/work/ucsc_netsyntenic",
        }
    ) == "netSyntenic 'human mouse.ucsc.net' /work/ucsc_netsyntenic/out.ucsc.net"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ucsc_netsyntenic" / "out.ucsc.net",
    ]


def test_ucsc_netsyntenic_validates_required_input() -> None:
    node_class = _node_class("ucsc_netsyntenic")

    assert node_class.VALIDATE_INPUTS({}) == "in_net is required"
    assert node_class.VALIDATE_INPUTS({"in_net": "example.ucsc.net"}) is True


def test_ucsc_netchainsubset_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["ucsc_netchainsubset"]

    assert info["display_name"] == "netChainSubset"
    assert info["category"] == "genomics"
    assert info["description"] == "Create a UCSC chain file containing only chains that appear in a net file."
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["out"]
    assert info["required_executables"] == ["netChainSubset"]
    assert info["required_conda_packages"] == ["ucsc-netchainsubset"]
    assert info["documentation_url"] == "https://genome.ucsc.edu/goldenPath/help/net.html"
    assert info["citation_dois"] == ["10.1093/bib/bbs038"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bib/bbs038"]
    assert "UCSC genome browser" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "liftOver" in info["search_aliases"]
    assert info["input"]["required"]["in_net"][0] == "FILE"
    assert info["input"]["required"]["in_chain"][0] == "FILE"
    assert info["input"]["optional"]["splitOnInsert"][0] == "BOOLEAN"
    assert info["input"]["optional"]["wholeChains"][1]["default"] is False
    assert info["input"]["optional"]["skipMissing"][1]["default"] is False


def test_ucsc_netchainsubset_renders_flags_and_output(tmp_path: Path) -> None:
    node_class = _node_class("ucsc_netchainsubset")

    assert node_class.render_command(
        {
            "in_net": "target net.ucsc.net",
            "in_chain": "source chain.chain",
            "splitOnInsert": True,
            "wholeChains": False,
            "skipMissing": True,
            "output": "/work/ucsc_netchainsubset",
        }
    ) == (
        "netChainSubset 'target net.ucsc.net' 'source chain.chain' "
        "/work/ucsc_netchainsubset/out.chain -splitOnInsert -skipMissing"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ucsc_netchainsubset" / "out.chain",
    ]


def test_ucsc_netchainsubset_validates_required_inputs() -> None:
    node_class = _node_class("ucsc_netchainsubset")

    assert node_class.VALIDATE_INPUTS({}) == "in_net is required"
    assert node_class.VALIDATE_INPUTS({"in_net": "target.net"}) == "in_chain is required"
    assert node_class.VALIDATE_INPUTS({"in_net": "target.net", "in_chain": "source.chain"}) is True


def test_ucsc_netfilter_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["ucsc_netfilter"]

    assert info["display_name"] == "netFilter"
    assert info["category"] == "genomics"
    assert info["description"] == "Filter out parts of a UCSC net alignment file."
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["out"]
    assert info["required_executables"] == ["netFilter"]
    assert info["required_conda_packages"] == ["ucsc-netfilter"]
    assert info["documentation_url"] == "https://genome.ucsc.edu/goldenPath/help/net.html"
    assert info["citation_dois"] == ["10.1093/bib/bbs038"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bib/bbs038"]
    assert "UCSC genome browser" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "synteny filter" in info["search_aliases"]
    assert info["input"]["required"]["in_net"][0] == "FILE"
    assert info["input"]["optional"]["syn_filter"][1]["default"] == "skipsyn"
    assert info["input"]["optional"]["syn_filter"][1]["options"] == ["skipsyn", "filtersyn"]
    assert info["input"]["optional"]["syntype"][1]["options"] == ["-syn", "-chimpSyn", "-nonsyn"]
    assert info["input"]["optional"]["minSynScore"][0] == "INT"
    assert info["input"]["optional"]["minSynSize"][1]["min"] == 0
    assert info["input"]["optional"]["minSynAli"][1]["min"] == 0
    assert info["input"]["optional"]["minGap"][1]["min"] == 0


def test_ucsc_netfilter_renders_synteny_filters_and_output(tmp_path: Path) -> None:
    node_class = _node_class("ucsc_netfilter")

    assert node_class.render_command(
        {
            "in_net": "target query.ucsc.net",
            "syn_filter": "filtersyn",
            "syntype": "-syn",
            "minSynScore": 200000,
            "minSynSize": 20000,
            "minSynAli": 10000,
            "minGap": 300,
            "output": "/work/ucsc_netfilter",
        }
    ) == (
        "netFilter 'target query.ucsc.net' -syn -minSynScore=200000 -minSynSize=20000 "
        "-minSynAli=10000 -minGap=300 > /work/ucsc_netfilter/out.ucsc.net"
    )
    assert node_class.render_command(
        {
            "in_net": "target query.ucsc.net",
            "syn_filter": "skipsyn",
            "syntype": "-nonsyn",
            "minSynScore": 200000,
            "minGap": 300,
            "output": "/work/ucsc_netfilter",
        }
    ) == "netFilter 'target query.ucsc.net' -minGap=300 > /work/ucsc_netfilter/out.ucsc.net"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ucsc_netfilter" / "out.ucsc.net",
    ]


def test_ucsc_netfilter_validates_required_input_modes_and_thresholds() -> None:
    node_class = _node_class("ucsc_netfilter")

    assert node_class.VALIDATE_INPUTS({}) == "in_net is required"
    assert node_class.VALIDATE_INPUTS({"in_net": "input.net", "syn_filter": "bad"}) == (
        "syn_filter must be one of: skipsyn, filtersyn"
    )
    assert node_class.VALIDATE_INPUTS({"in_net": "input.net", "syn_filter": "filtersyn", "syntype": "-bad"}) == (
        "syntype must be one of: -syn, -chimpSyn, -nonsyn"
    )
    assert node_class.VALIDATE_INPUTS({"in_net": "input.net", "minSynSize": -1}) == (
        "minSynSize must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"in_net": "input.net", "minSynAli": -1}) == (
        "minSynAli must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"in_net": "input.net", "minGap": -1}) == (
        "minGap must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"in_net": "input.net", "syn_filter": "filtersyn", "syntype": "-syn"}) is True


def test_ucsc_chainprenet_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["ucsc_chainprenet"]

    assert info["display_name"] == "chainPreNet"
    assert info["category"] == "genomics"
    assert info["description"] == "Remove UCSC chains that do not have a chance of being netted."
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["out"]
    assert info["required_executables"] == ["chainPreNet"]
    assert info["required_conda_packages"] == ["ucsc-chainprenet"]
    assert info["documentation_url"] == "https://genome.ucsc.edu/goldenPath/help/chain.html"
    assert info["citation_dois"] == ["10.1093/bib/bbs038"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bib/bbs038"]
    assert "UCSC genome browser" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "netted chains" in info["search_aliases"]
    assert info["input"]["required"]["in_chain"][0] == "FILE"
    assert info["input"]["optional"]["target_reference_index_source_selector"][1]["default"] == "history"
    assert info["input"]["optional"]["target_reference_index_source_selector"][1]["options"] == ["cached", "history"]
    assert info["input"]["optional"]["in_tar_ref_index"][0] == "FILE"
    assert info["input"]["optional"]["tar_ref_index_path"][0] == "STRING"
    assert info["input"]["optional"]["query_reference_index_source_selector"][1]["options"] == ["cached", "history"]
    assert info["input"]["optional"]["in_que_ref_index"][0] == "FILE"
    assert info["input"]["optional"]["que_ref_index_path"][0] == "STRING"
    assert info["input"]["optional"]["pad"][1]["min"] == 0
    assert info["input"]["optional"]["inclHap"][0] == "BOOLEAN"


def test_ucsc_chainprenet_renders_history_and_cached_index_commands(tmp_path: Path) -> None:
    node_class = _node_class("ucsc_chainprenet")

    assert node_class.render_command(
        {
            "in_chain": "input chain.chain",
            "target_reference_index_source_selector": "history",
            "in_tar_ref_index": "hg38 chr20.fai",
            "query_reference_index_source_selector": "history",
            "in_que_ref_index": "mm39 chr2.fai",
            "pad": 1000,
            "inclHap": True,
            "output": "/work/ucsc_chainprenet",
        }
    ) == (
        "chainPreNet 'input chain.chain' 'hg38 chr20.fai' 'mm39 chr2.fai' "
        "/work/ucsc_chainprenet/out.chain -pad=1000 -inclHap"
    )
    assert node_class.render_command(
        {
            "in_chain": "input.chain",
            "target_reference_index_source_selector": "cached",
            "tar_ref_index_path": "/indexes/hg38.chr20.fai",
            "query_reference_index_source_selector": "cached",
            "que_ref_index_path": "/indexes/mm39.chr2.fai",
            "output": "/work/ucsc_chainprenet",
        }
    ) == (
        "chainPreNet input.chain /indexes/hg38.chr20.fai /indexes/mm39.chr2.fai "
        "/work/ucsc_chainprenet/out.chain"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ucsc_chainprenet" / "out.chain",
    ]


def test_ucsc_chainprenet_validates_required_inputs_reference_sources_and_pad() -> None:
    node_class = _node_class("ucsc_chainprenet")

    assert node_class.VALIDATE_INPUTS({}) == "in_chain is required"
    assert node_class.VALIDATE_INPUTS({"in_chain": "input.chain"}) == "in_tar_ref_index is required"
    assert node_class.VALIDATE_INPUTS({"in_chain": "input.chain", "in_tar_ref_index": "target.fai"}) == (
        "in_que_ref_index is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"in_chain": "input.chain", "target_reference_index_source_selector": "bad"}
    ) == "target_reference_index_source_selector must be one of: cached, history"
    assert node_class.VALIDATE_INPUTS(
        {
            "in_chain": "input.chain",
            "target_reference_index_source_selector": "cached",
            "tar_ref_index_path": "/indexes/target.fai",
            "query_reference_index_source_selector": "cached",
        }
    ) == "que_ref_index_path is required"
    assert node_class.VALIDATE_INPUTS(
        {
            "in_chain": "input.chain",
            "in_tar_ref_index": "target.fai",
            "in_que_ref_index": "query.fai",
            "pad": -1,
        }
    ) == "pad must be greater than or equal to 0"
    assert node_class.VALIDATE_INPUTS(
        {"in_chain": "input.chain", "in_tar_ref_index": "target.fai", "in_que_ref_index": "query.fai"}
    ) is True


def test_ucsc_nettoaxt_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["ucsc_nettoaxt"]

    assert info["display_name"] == "netToAxt"
    assert info["category"] == "genomics"
    assert info["description"] == "Convert UCSC net and chain alignments to AXT format."
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["out"]
    assert info["required_executables"] == ["netToAxt"]
    assert info["required_conda_packages"] == ["ucsc-nettoaxt"]
    assert info["documentation_url"] == "https://genome.ucsc.edu/goldenPath/help/axt.html"
    assert info["citation_dois"] == ["10.1093/bib/bbs038"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bib/bbs038"]
    assert "UCSC genome browser" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "net to AXT" in info["search_aliases"]
    assert info["input"]["required"]["in_net"][0] == "FILE"
    assert info["input"]["required"]["in_chain"][0] == "FILE"
    assert info["input"]["required"]["in_target"][0] == "FILE"
    assert info["input"]["required"]["in_query"][0] == "FILE"
    assert info["input"]["optional"]["qChain"][0] == "BOOLEAN"
    assert info["input"]["optional"]["maxGap"][1]["min"] == 0
    assert info["input"]["optional"]["noSplit"][0] == "BOOLEAN"


def test_ucsc_nettoaxt_renders_flags_and_output(tmp_path: Path) -> None:
    node_class = _node_class("ucsc_nettoaxt")

    assert node_class.render_command(
        {
            "in_net": "target query.ucsc.net",
            "in_chain": "target query.chain",
            "in_target": "target.2bit",
            "in_query": "query.2bit",
            "qChain": True,
            "maxGap": 250,
            "noSplit": True,
            "output": "/work/ucsc_nettoaxt",
        }
    ) == (
        "netToAxt 'target query.ucsc.net' 'target query.chain' target.2bit query.2bit "
        "/work/ucsc_nettoaxt/out.axt -qChain -maxGap=250 -noSplit"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ucsc_nettoaxt" / "out.axt",
    ]


def test_ucsc_nettoaxt_validates_required_inputs_and_max_gap() -> None:
    node_class = _node_class("ucsc_nettoaxt")

    assert node_class.VALIDATE_INPUTS({}) == "in_net is required"
    assert node_class.VALIDATE_INPUTS({"in_net": "input.net"}) == "in_chain is required"
    assert node_class.VALIDATE_INPUTS({"in_net": "input.net", "in_chain": "input.chain"}) == (
        "in_target is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"in_net": "input.net", "in_chain": "input.chain", "in_target": "target.2bit"}
    ) == "in_query is required"
    assert node_class.VALIDATE_INPUTS(
        {
            "in_net": "input.net",
            "in_chain": "input.chain",
            "in_target": "target.2bit",
            "in_query": "query.2bit",
            "maxGap": -1,
        }
    ) == "maxGap must be greater than or equal to 0"
    assert node_class.VALIDATE_INPUTS(
        {"in_net": "input.net", "in_chain": "input.chain", "in_target": "target.2bit", "in_query": "query.2bit"}
    ) is True


def test_ucsc_twobittofa_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["ucsc-twobittofa"]

    assert info["display_name"] == "twoBitToFa"
    assert info["category"] == "genomics"
    assert info["description"] == "Convert all or part of a TwoBit sequence file to FASTA."
    assert info["output"] == ["FASTA"]
    assert info["output_name"] == ["fasta_output"]
    assert info["required_executables"] == ["twoBitToFa"]
    assert info["required_conda_packages"] == ["ucsc-twobittofa"]
    assert info["documentation_url"] == "https://genome.ucsc.edu/goldenpath/help/twoBit.html"
    assert info["citation_dois"] == ["10.1093/bib/bbs038"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bib/bbs038"]
    assert "UCSC genome browser" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "2bit to FASTA" in info["search_aliases"]
    assert info["input"]["required"]["twobit_input"][0] == "FILE"
    assert info["input"]["optional"]["seq"][0] == "STRING"
    assert info["input"]["optional"]["start"][1]["min"] == 0
    assert info["input"]["optional"]["end"][1]["min"] == 0
    assert info["input"]["optional"]["seqList"][0] == "FILE"
    assert info["input"]["optional"]["noMask"][0] == "BOOLEAN"


def test_ucsc_twobittofa_renders_region_list_flags_and_output(tmp_path: Path) -> None:
    node_class = _node_class("ucsc-twobittofa")

    assert node_class.render_command(
        {
            "twobit_input": "genome input.2bit",
            "seq": "chr1",
            "start": 100,
            "end": 250,
            "seqList": "regions list.txt",
            "noMask": True,
            "output": "/work/ucsc-twobittofa",
        }
    ) == (
        "twoBitToFa 'genome input.2bit' /work/ucsc-twobittofa/fasta_output.fa "
        "-seq=chr1 -start=100 -end=250 '-seqList=regions list.txt' -noMask"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ucsc-twobittofa" / "fasta_output.fa",
    ]


def test_ucsc_twobittofa_validates_required_input_coordinates_and_region_sources() -> None:
    node_class = _node_class("ucsc-twobittofa")

    assert node_class.VALIDATE_INPUTS({}) == "twobit_input is required"
    assert node_class.VALIDATE_INPUTS({"twobit_input": "input.2bit", "start": -1}) == (
        "start must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"twobit_input": "input.2bit", "end": -1}) == (
        "end must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"twobit_input": "input.2bit", "start": 250, "end": 100}) == (
        "end must be greater than start, but the range is 250 to 100"
    )
    # A start of 0 without an end asks for the whole sequence, which the tool gives.
    assert node_class.VALIDATE_INPUTS({"twobit_input": "input.2bit", "seq": "chr1", "start": 0}) is True
    assert node_class.VALIDATE_INPUTS({"twobit_input": "input.2bit", "seq": "chr1", "seqList": "regions.txt"}) == (
        "seq and seqList cannot both be set"
    )
    assert node_class.VALIDATE_INPUTS({"twobit_input": "input.2bit", "seq": "chr1", "start": 0, "end": 10}) is True


def test_ucsc_wigtobigwig_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["ucsc_wigtobigwig"]

    assert info["display_name"] == "wigtobigwig"
    assert info["category"] == "genomics"
    assert info["description"] == "Convert bedGraph or Wiggle data to an indexed bigWig track."
    assert info["output"] == ["BIGWIG"]
    assert info["output_name"] == ["out_file1"]
    assert info["required_executables"] == ["grep", "wigToBigWig"]
    assert info["required_conda_packages"] == ["ucsc-wigtobigwig", "grep"]
    assert info["documentation_url"] == "https://genome.ucsc.edu/goldenPath/help/bigWig.html"
    assert info["citation_dois"] == ["10.1093/bioinformatics/btq351"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btq351"]
    assert "BigWig and BigBed" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "wigToBigWig" in info["search_aliases"]
    assert info["input"]["required"]["input1"][0] == "FILE"
    assert info["input"]["optional"]["genome_type_select"][1]["options"] == ["indexed", "history"]
    assert info["input"]["optional"]["chromfile"][0] == "FILE"
    assert info["input"]["optional"]["index_len_path"][0] == "STRING"
    assert info["input"]["optional"]["settingsType"][1]["options"] == ["preset", "full"]
    assert info["input"]["optional"]["blockSize"][1]["min"] == 1
    assert info["input"]["optional"]["itemsPerSlot"][1]["min"] == 1
    assert info["input"]["optional"]["clip"][0] == "BOOLEAN"
    assert info["input"]["optional"]["unc"][0] == "BOOLEAN"


def test_ucsc_wigtobigwig_renders_history_full_and_indexed_preset_commands(tmp_path: Path) -> None:
    node_class = _node_class("ucsc_wigtobigwig")

    history_command = node_class.render_command(
        {
            "input1": "signal track.wig",
            "genome_type_select": "history",
            "chromfile": "hg17 lengths.len",
            "settingsType": "full",
            "blockSize": 256,
            "itemsPerSlot": 1024,
            "clip": True,
            "unc": False,
            "output": "/work/ucsc_wigtobigwig",
        }
    )
    assert history_command.startswith(
        "mkdir -p /work/ucsc_wigtobigwig && "
        "grep -v '^track' 'signal track.wig' > /work/ucsc_wigtobigwig/trackless && "
        "{ wigToBigWig /work/ucsc_wigtobigwig/trackless 'hg17 lengths.len' "
        "/work/ucsc_wigtobigwig/out_file1.bw -blockSize=256 -itemsPerSlot=1024 -clip"
    )
    assert "needLargeMem: trying to allocate 0 bytes|^Error" in history_command
    indexed_command = node_class.render_command(
        {
            "input1": "signal.bedgraph",
            "genome_type_select": "indexed",
            "index_len_path": "/indexes/hg17.len",
            "settingsType": "preset",
            "output": "/work/ucsc_wigtobigwig",
        }
    )
    assert indexed_command.startswith(
        "mkdir -p /work/ucsc_wigtobigwig && "
        "grep -v '^track' signal.bedgraph > /work/ucsc_wigtobigwig/trackless && "
        "{ wigToBigWig /work/ucsc_wigtobigwig/trackless /indexes/hg17.len "
        "/work/ucsc_wigtobigwig/out_file1.bw -clip"
    )
    assert "needLargeMem: trying to allocate 0 bytes|^Error" in indexed_command

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ucsc_wigtobigwig" / "out_file1.bw",
    ]


def test_ucsc_wigtobigwig_validates_reference_settings_and_numeric_options() -> None:
    node_class = _node_class("ucsc_wigtobigwig")

    assert node_class.VALIDATE_INPUTS({}) == "input1 is required"
    assert node_class.VALIDATE_INPUTS({"input1": "signal.wig"}) == "index_len_path is required"
    assert node_class.VALIDATE_INPUTS({"input1": "signal.wig", "genome_type_select": "bad"}) == (
        "genome_type_select must be one of: indexed, history"
    )
    assert node_class.VALIDATE_INPUTS({"input1": "signal.wig", "genome_type_select": "history"}) == (
        "chromfile is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input1": "signal.wig", "index_len_path": "/indexes/hg17.len", "settingsType": "bad"}
    ) == "settingsType must be one of: preset, full"
    assert node_class.VALIDATE_INPUTS(
        {
            "input1": "signal.wig",
            "index_len_path": "/indexes/hg17.len",
            "settingsType": "full",
            "blockSize": 0,
        }
    ) == "blockSize must be greater than or equal to 1"
    assert node_class.VALIDATE_INPUTS(
        {
            "input1": "signal.wig",
            "index_len_path": "/indexes/hg17.len",
            "settingsType": "full",
            "blockSize": 256,
            "itemsPerSlot": 0,
        }
    ) == "itemsPerSlot must be greater than or equal to 1"
    assert node_class.VALIDATE_INPUTS({"input1": "signal.wig", "index_len_path": "/indexes/hg17.len"}) is True


def test_ucsc_axtomaf_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["ucsc_axtomaf"]

    assert info["display_name"] == "axtToMaf"
    assert info["category"] == "genomics"
    assert info["description"] == "Convert UCSC AXT pairwise alignments to MAF format."
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["out"]
    assert info["required_executables"] == ["axtToMaf"]
    assert info["required_conda_packages"] == ["ucsc-axttomaf"]
    assert info["documentation_url"] == "https://genome.ucsc.edu/FAQ/FAQformat.html#format5"
    assert info["citation_dois"] == ["10.1093/bib/bbs038"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bib/bbs038"]
    assert "UCSC genome browser" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "AXT to MAF" in info["search_aliases"]
    assert info["input"]["required"]["in_axt"][0] == "FILE"
    assert info["input"]["optional"]["target_reference_index_source_selector"][1]["options"] == ["cached", "history"]
    assert info["input"]["optional"]["in_tar_ref_index"][0] == "FILE"
    assert info["input"]["optional"]["tar_ref_index_path"][0] == "STRING"
    assert info["input"]["optional"]["query_reference_index_source_selector"][1]["options"] == ["cached", "history"]
    assert info["input"]["optional"]["in_que_ref_index"][0] == "FILE"
    assert info["input"]["optional"]["que_ref_index_path"][0] == "STRING"
    assert info["input"]["optional"]["t_prefix"][0] == "STRING"
    assert info["input"]["optional"]["q_prefix"][0] == "STRING"
    assert info["input"]["optional"]["score"][0] == "BOOLEAN"
    assert info["input"]["optional"]["scoreZero"][0] == "BOOLEAN"


def test_ucsc_axtomaf_renders_history_cached_prefix_and_score_commands(tmp_path: Path) -> None:
    node_class = _node_class("ucsc_axtomaf")

    assert node_class.render_command(
        {
            "in_axt": "pairwise input.axt",
            "target_reference_index_source_selector": "history",
            "in_tar_ref_index": "hg38.fasta.fai",
            "query_reference_index_source_selector": "history",
            "in_que_ref_index": "mm39.fasta.fai",
            "t_prefix": "hg38.",
            "q_prefix": "mm39.",
            "score": True,
            "scoreZero": True,
            "output": "/work/ucsc_axtomaf",
        }
    ) == (
        "axtToMaf 'pairwise input.axt' hg38.fasta.fai mm39.fasta.fai -tPrefix=hg38. -qPrefix=mm39. "
        "-score -scoreZero /work/ucsc_axtomaf/out.maf"
    )
    assert node_class.render_command(
        {
            "in_axt": "input.axt",
            "target_reference_index_source_selector": "cached",
            "tar_ref_index_path": "/indexes/hg38.fai",
            "query_reference_index_source_selector": "cached",
            "que_ref_index_path": "/indexes/mm39.fai",
            "output": "/work/ucsc_axtomaf",
        }
    ) == "axtToMaf input.axt /indexes/hg38.fai /indexes/mm39.fai /work/ucsc_axtomaf/out.maf"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ucsc_axtomaf" / "out.maf",
    ]


def test_ucsc_axtomaf_validates_required_inputs_reference_sources_and_prefixes() -> None:
    node_class = _node_class("ucsc_axtomaf")

    assert node_class.VALIDATE_INPUTS({}) == "in_axt is required"
    assert node_class.VALIDATE_INPUTS({"in_axt": "input.axt"}) == "in_tar_ref_index is required"
    assert node_class.VALIDATE_INPUTS({"in_axt": "input.axt", "in_tar_ref_index": "target.fai"}) == (
        "in_que_ref_index is required"
    )
    assert node_class.VALIDATE_INPUTS({"in_axt": "input.axt", "target_reference_index_source_selector": "bad"}) == (
        "target_reference_index_source_selector must be one of: cached, history"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "in_axt": "input.axt",
            "target_reference_index_source_selector": "cached",
            "tar_ref_index_path": "/indexes/target.fai",
            "query_reference_index_source_selector": "cached",
        }
    ) == "que_ref_index_path is required"
    assert node_class.VALIDATE_INPUTS(
        {"in_axt": "input.axt", "in_tar_ref_index": "target.fai", "in_que_ref_index": "query.fai", "t_prefix": "bad prefix"}
    ) == "t_prefix cannot contain spaces"
    assert node_class.VALIDATE_INPUTS(
        {"in_axt": "input.axt", "in_tar_ref_index": "target.fai", "in_que_ref_index": "query.fai"}
    ) is True


def test_ucsc_axtchain_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["ucsc_axtchain"]

    assert info["display_name"] == "axtChain"
    assert info["category"] == "genomics"
    assert info["description"] == "Chain together UCSC AXT or PSL pairwise alignments into chain format."
    assert info["output"] == ["FILE", "TXT"]
    assert info["output_name"] == ["out", "out_details"]
    assert info["required_executables"] == ["axtChain", "gzip"]
    assert info["required_conda_packages"] == ["ucsc-axtchain"]
    assert info["documentation_url"] == "https://github.com/ucscGenomeBrowser/kent/blob/master/src/hg/mouseStuff/axtChain/axtChain.c"
    assert info["citation_dois"] == ["10.1093/bib/bbs038"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bib/bbs038"]
    assert "UCSC genome browser" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "chain together axt" in info["search_aliases"]
    assert info["input"]["required"]["in_aln"][0] == "FILE"
    assert info["input"]["required"]["in_target"][0] == "FASTA"
    assert info["input"]["required"]["in_query"][0] == "FASTA"
    assert info["input"]["required"]["alignment_format"][1]["options"] == ["axt", "psl"]
    assert info["input"]["optional"]["linear_gap"][1]["default"] == "loose"
    assert info["input"]["optional"]["linear_gap"][1]["options"] == ["loose", "medium", "linear_gap_file"]
    assert info["input"]["optional"]["lineargap_input"][0] == "FILE"
    assert info["input"]["optional"]["minScore"][1]["min"] == 0
    assert info["input"]["optional"]["scoreScheme"][0] == "FILE"
    assert info["input"]["optional"]["details_output"][0] == "BOOLEAN"


def test_ucsc_axtchain_renders_axt_psl_gap_options_details_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("ucsc_axtchain")

    assert node_class.render_command(
        {
            "in_aln": "hg38 chrM.mm39 chrM.axt.gz",
            "in_target": "hg38.chrM.fa",
            "in_query": "mm39.chrM.fa",
            "alignment_format": "axt",
            "output": "/work/ucsc_axtchain",
        }
    ) == (
        "axtChain -faQ -faT -linearGap=loose <(gzip -cdfq 'hg38 chrM.mm39 chrM.axt.gz') "
        "hg38.chrM.fa mm39.chrM.fa /work/ucsc_axtchain/out.chain"
    )
    assert node_class.render_command(
        {
            "in_aln": "mm39.chrM.hg38.chrM.psl",
            "in_target": "target seq.fa",
            "in_query": "query seq.fa",
            "alignment_format": "psl",
            "linear_gap": "linear_gap_file",
            "lineargap_input": "linear gaps.tab",
            "minScore": 2000,
            "scoreScheme": "blastz scores.txt",
            "details_output": True,
            "output": "/work/ucsc_axtchain",
        }
    ) == (
        "axtChain -faQ -faT -psl -minScore=2000 '-scoreScheme=blastz scores.txt' "
        "-details=/work/ucsc_axtchain/out_details.txt '-linearGap=linear gaps.tab' "
        "<(gzip -cdfq mm39.chrM.hg38.chrM.psl) 'target seq.fa' 'query seq.fa' "
        "/work/ucsc_axtchain/out.chain"
    )
    assert node_class.render_command(
        {
            "in_aln": "aligned.psl.gz",
            "in_target": "target.fa",
            "in_query": "query.fa",
            "alignment_format": "psl",
            "linear_gap": "medium",
            "output": "/work/ucsc_axtchain",
        }
    ) == (
        "axtChain -faQ -faT -psl -linearGap=medium <(gzip -cdfq aligned.psl.gz) "
        "target.fa query.fa /work/ucsc_axtchain/out.chain"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ucsc_axtchain" / "out.chain",
    ]
    assert node_class.PLAN_OUTPUTS({"details_output": True}, tmp_path) == [
        tmp_path / "ucsc_axtchain" / "out.chain",
        tmp_path / "ucsc_axtchain" / "out_details.txt",
    ]


def test_ucsc_axtchain_validates_required_inputs_formats_gap_options_and_scores() -> None:
    node_class = _node_class("ucsc_axtchain")

    assert node_class.VALIDATE_INPUTS({}) == "in_aln is required"
    assert node_class.VALIDATE_INPUTS({"in_aln": "input.axt"}) == "in_target is required"
    assert node_class.VALIDATE_INPUTS({"in_aln": "input.axt", "in_target": "target.fa"}) == (
        "in_query is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"in_aln": "input.axt", "in_target": "target.fa", "in_query": "query.fa", "alignment_format": "bad"}
    ) == "alignment_format must be one of: axt, psl"
    assert node_class.VALIDATE_INPUTS(
        {
            "in_aln": "input.axt",
            "in_target": "target.fa",
            "in_query": "query.fa",
            "alignment_format": "axt",
            "linear_gap": "bad",
        }
    ) == "linear_gap must be one of: loose, medium, linear_gap_file"
    assert node_class.VALIDATE_INPUTS(
        {
            "in_aln": "input.axt",
            "in_target": "target.fa",
            "in_query": "query.fa",
            "alignment_format": "axt",
            "linear_gap": "linear_gap_file",
        }
    ) == "lineargap_input is required when linear_gap is linear_gap_file"
    assert node_class.VALIDATE_INPUTS(
        {
            "in_aln": "input.axt",
            "in_target": "target.fa",
            "in_query": "query.fa",
            "alignment_format": "axt",
            "minScore": -1,
        }
    ) == "minScore must be greater than or equal to 0"
    assert node_class.VALIDATE_INPUTS(
        {"in_aln": "input.axt", "in_target": "target.fa", "in_query": "query.fa"}
    ) == "alignment_format is required because staged paths do not preserve AXT/PSL suffix semantics"
    assert node_class.VALIDATE_INPUTS(
        {
            "in_aln": "input.axt",
            "in_target": "target.fa",
            "in_query": "query.fa",
            "alignment_format": "axt",
        }
    ) is True


def test_ucsc_chainnet_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["ucsc_chainnet"]

    assert info["display_name"] == "chainNet"
    assert info["category"] == "genomics"
    assert info["description"] == "Create target and query UCSC net alignment files from chain alignments."
    assert info["output"] == ["FILE", "FILE"]
    assert info["output_name"] == ["targetNet", "queryNet"]
    assert info["required_executables"] == ["chainNet"]
    assert info["required_conda_packages"] == ["ucsc-chainnet"]
    assert info["documentation_url"] == "https://genome.ucsc.edu/goldenPath/help/net.html"
    assert info["citation_dois"] == ["10.1093/bib/bbs038"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bib/bbs038"]
    assert "UCSC genome browser" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "alignment nets" in info["search_aliases"]
    assert info["input"]["required"]["in_chain"][0] == "FILE"
    assert info["input"]["optional"]["target_reference_index_source_selector"][1]["options"] == ["cached", "history"]
    assert info["input"]["optional"]["in_tar_ref_index"][0] == "FILE"
    assert info["input"]["optional"]["tar_ref_index_path"][0] == "STRING"
    assert info["input"]["optional"]["query_reference_index_source_selector"][1]["options"] == ["cached", "history"]
    assert info["input"]["optional"]["in_que_ref_index"][0] == "FILE"
    assert info["input"]["optional"]["que_ref_index_path"][0] == "STRING"
    assert info["input"]["optional"]["minSpace"][1]["min"] == 0
    assert info["input"]["optional"]["minFill"][1]["min"] == 0
    assert info["input"]["optional"]["minScore"][0] == "INT"
    assert info["input"]["optional"]["inclHap"][0] == "BOOLEAN"
    assert info["input"]["optional"]["verbose"][0] == "INT"


def test_ucsc_chainnet_renders_history_cached_options_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("ucsc_chainnet")

    assert node_class.render_command(
        {
            "in_chain": "input chain.chain",
            "target_reference_index_source_selector": "history",
            "in_tar_ref_index": "hg38 chr20.fai",
            "query_reference_index_source_selector": "history",
            "in_que_ref_index": "mm39 chr2.fai",
            "minSpace": 25,
            "minFill": 12,
            "minScore": 1200,
            "inclHap": True,
            "verbose": 2,
            "output": "/work/ucsc_chainnet",
        }
    ) == (
        "chainNet 'input chain.chain' 'hg38 chr20.fai' 'mm39 chr2.fai' "
        "/work/ucsc_chainnet/target.net /work/ucsc_chainnet/query.net "
        "-minSpace=25 -minFill=12 -minScore=1200 -inclHap -verbose=2"
    )
    assert node_class.render_command(
        {
            "in_chain": "input.chain",
            "target_reference_index_source_selector": "cached",
            "tar_ref_index_path": "/indexes/hg38.fai",
            "query_reference_index_source_selector": "cached",
            "que_ref_index_path": "/indexes/mm39.fai",
            "output": "/work/ucsc_chainnet",
        }
    ) == "chainNet input.chain /indexes/hg38.fai /indexes/mm39.fai /work/ucsc_chainnet/target.net /work/ucsc_chainnet/query.net"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ucsc_chainnet" / "target.net",
        tmp_path / "ucsc_chainnet" / "query.net",
    ]


def test_ucsc_chainnet_validates_required_inputs_reference_sources_and_options() -> None:
    node_class = _node_class("ucsc_chainnet")

    assert node_class.VALIDATE_INPUTS({}) == "in_chain is required"
    assert node_class.VALIDATE_INPUTS({"in_chain": "input.chain"}) == "in_tar_ref_index is required"
    assert node_class.VALIDATE_INPUTS({"in_chain": "input.chain", "in_tar_ref_index": "target.fai"}) == (
        "in_que_ref_index is required"
    )
    assert node_class.VALIDATE_INPUTS({"in_chain": "input.chain", "target_reference_index_source_selector": "bad"}) == (
        "target_reference_index_source_selector must be one of: cached, history"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "in_chain": "input.chain",
            "target_reference_index_source_selector": "cached",
            "tar_ref_index_path": "/indexes/target.fai",
            "query_reference_index_source_selector": "cached",
        }
    ) == "que_ref_index_path is required"
    assert node_class.VALIDATE_INPUTS(
        {"in_chain": "input.chain", "in_tar_ref_index": "target.fai", "in_que_ref_index": "query.fai", "minSpace": -1}
    ) == "minSpace must be greater than or equal to 0"
    assert node_class.VALIDATE_INPUTS(
        {"in_chain": "input.chain", "in_tar_ref_index": "target.fai", "in_que_ref_index": "query.fai", "minFill": -1}
    ) == "minFill must be greater than or equal to 0"
    assert node_class.VALIDATE_INPUTS(
        {"in_chain": "input.chain", "in_tar_ref_index": "target.fai", "in_que_ref_index": "query.fai", "verbose": -1}
    ) == "verbose must be greater than or equal to 0"
    assert node_class.VALIDATE_INPUTS(
        {"in_chain": "input.chain", "in_tar_ref_index": "target.fai", "in_que_ref_index": "query.fai"}
    ) is True


def test_fasplit_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["fasplit"]

    assert info["display_name"] == "faSplit"
    assert info["category"] == "genomics"
    assert info["description"] == "Split a FASTA file into multiple FASTA files."
    assert info["output"] == ["DIRECTORY", "TXT"]
    assert info["output_name"] == ["output_list", "lift_file"]
    assert info["required_executables"] == ["faSplit"]
    assert info["required_conda_packages"] == ["ucsc-fasplit"]
    assert info["documentation_url"] == "https://github.com/ucscGenomeBrowser/kent/blob/master/src/utils/faSplit/faSplit.c"
    assert info["citation_dois"] == ["10.1093/bib/bbs038"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bib/bbs038"]
    assert "UCSC genome browser" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "split FASTA" in info["search_aliases"]
    assert info["input"]["required"]["input"][0] == "FASTA"
    assert info["input"]["optional"]["split_type"][1]["default"] == "sequence"
    assert info["input"]["optional"]["split_type"][1]["options"] == [
        "sequence",
        "base",
        "size",
        "byname",
        "about",
        "gap",
    ]
    assert info["input"]["optional"]["count"][1]["default"] == ""
    assert info["input"]["optional"]["maxN"][1]["min"] == 0
    assert info["input"]["optional"]["oneFile"][0] == "BOOLEAN"
    assert info["input"]["optional"]["extra"][1]["min"] == 0
    assert info["input"]["optional"]["lift"][0] == "BOOLEAN"
    assert info["input"]["optional"]["minGapSize"][1]["min"] == 1
    assert info["input"]["optional"]["noGapDrops"][0] == "BOOLEAN"
    assert info["input"]["optional"]["outDirDepth"][1]["min"] == 0
    assert info["input"]["optional"]["prefixLength"][1]["min"] == 1


def test_fasplit_renders_galaxy_modes_advanced_options_and_output_directory(tmp_path: Path) -> None:
    node_class = _node_class("fasplit")

    assert node_class.render_command(
        {
            "input": "CDS input.fa",
            "split_type": "sequence",
            "count": 5,
            "output": "/work/fasplit",
        }
    ) == "mkdir -p /work/fasplit/output_list && faSplit sequence 'CDS input.fa' 5 /work/fasplit/output_list/"
    assert node_class.render_command(
        {
            "input": "scaffolds.fa",
            "split_type": "byname",
            "prefixLength": 8,
            "outDirDepth": 2,
            "output": "/work/fasplit",
        }
    ) == "mkdir -p /work/fasplit/output_list && faSplit -outDirDepth=2 -prefixLength=8 byname scaffolds.fa /work/fasplit/output_list/"
    assert node_class.render_command(
        {
            "input": "chr1.fa",
            "split_type": "gap",
            "count": 20000,
            "maxN": 900,
            "oneFile": True,
            "lift": True,
            "minGapSize": 1000,
            "noGapDrops": True,
            "output": "/work/fasplit",
        }
    ) == (
        "mkdir -p /work/fasplit/output_list && faSplit -maxN=900 -oneFile "
        "-lift=/work/fasplit/fasplit.lft -minGapSize=1000 -noGapDrops gap chr1.fa 20000 "
        "/work/fasplit/output_list/ && mv /work/fasplit/output_list/.fa /work/fasplit/output_list/pieces.fa"
    )
    assert node_class.render_command(
        {
            "input": "chr1.fa",
            "split_type": "size",
            "count": 100,
            "extra": 10,
            "output": "/work/fasplit",
        }
    ) == "mkdir -p /work/fasplit/output_list && faSplit -extra=10 size chr1.fa 100 /work/fasplit/output_list/"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "fasplit" / "output_list",
    ]


def test_fasplit_validates_required_inputs_modes_counts_and_options() -> None:
    node_class = _node_class("fasplit")

    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "seqs.fa", "split_type": "bad"}) == (
        "split_type must be one of: sequence, base, size, byname, about, gap"
    )
    assert node_class.VALIDATE_INPUTS({"input": "seqs.fa", "split_type": "sequence", "count": 0}) == (
        "count must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"input": "seqs.fa", "split_type": "size", "maxN": -1}) == (
        "maxN must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"input": "seqs.fa", "split_type": "size", "extra": -1}) == (
        "extra must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"input": "seqs.fa", "split_type": "gap", "minGapSize": 0}) == (
        "minGapSize must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"input": "seqs.fa", "split_type": "byname", "outDirDepth": -1}) == (
        "outDirDepth must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"input": "seqs.fa", "split_type": "byname", "prefixLength": 0}) == (
        "prefixLength must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"input": "seqs.fa", "split_type": "byname"}) is True
    assert node_class.VALIDATE_INPUTS({"input": "seqs.fa", "split_type": "sequence", "count": 10}) is True


def test_fatovcf_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["fatovcf"]

    assert info["display_name"] == "faToVcf"
    assert info["category"] == "variant"
    assert info["description"] == "Convert a FASTA alignment file to Variant Call Format single-nucleotide differences."
    assert info["output"] == ["VCF"]
    assert info["output_name"] == ["out"]
    assert info["required_executables"] == ["faToVcf"]
    assert info["required_conda_packages"] == ["ucsc-fatovcf"]
    assert info["documentation_url"] == "https://github.com/ucscGenomeBrowser/kent/blob/master/src/hg/utils/faToVcf/faToVcf.c"
    assert info["citation_dois"] == ["10.1093/bib/bbs038"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bib/bbs038"]
    assert "UCSC genome browser" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "FASTA alignment to VCF" in info["search_aliases"]
    assert info["input"]["required"]["in_fasta"][0] == "FASTA"
    assert info["input"]["optional"]["refSeq"][1]["default"] == ""
    assert info["input"]["optional"]["refSeq"][1]["options"] == ["", "customRef"]
    assert info["input"]["optional"]["ref"][0] == "STRING"
    assert info["input"]["optional"]["ambiguous"][1]["options"] == ["", "-ambiguousToN", "-resolveAmbiguous"]
    assert info["input"]["optional"]["excludeFile"][0] == "FILE"
    assert info["input"]["optional"]["maxDiff"][1]["min"] == 0
    assert info["input"]["optional"]["maskSites"][0] == "VCF"
    assert info["input"]["optional"]["windowSize"][1]["min"] == 0
    assert info["input"]["optional"]["minAmbigInWindow"][1]["default"] == 2
    assert info["input"]["optional"]["includeNoAltN"][0] == "BOOLEAN"
    assert info["input"]["optional"]["minAc"][1]["min"] == 0
    assert info["input"]["optional"]["minAf"][1]["max"] == 1.0
    assert info["input"]["optional"]["startOffset"][1]["min"] == 0
    assert info["input"]["optional"]["includeRef"][0] == "BOOLEAN"
    assert info["input"]["optional"]["noGenotypes"][0] == "BOOLEAN"
    assert info["input"]["optional"]["vcfChrom"][0] == "STRING"


def test_fatovcf_renders_default_and_all_galaxy_options(tmp_path: Path) -> None:
    node_class = _node_class("fatovcf")

    assert node_class.render_command(
        {
            "in_fasta": "aligned sequences.fa",
            "output": "/work/fatovcf",
        }
    ) == "ln -s 'aligned sequences.fa' /work/fatovcf/in.fa && faToVcf /work/fatovcf/in.fa /work/fatovcf/out.vcf -maxDiff=0 -minAc=0 -minAf=0.0"
    assert node_class.render_command(
        {
            "in_fasta": "aligned.fa",
            "refSeq": "customRef",
            "ref": "sample3",
            "ambiguous": "-ambiguousToN",
            "excludeFile": "excluded samples.txt",
            "maxDiff": 3,
            "maskSites": "mask sites.vcf",
            "windowSize": 7,
            "minAmbigInWindow": 3,
            "includeNoAltN": True,
            "minAc": 1,
            "minAf": 0.1,
            "startOffset": 1,
            "includeRef": True,
            "noGenotypes": True,
            "vcfChrom": "sample1",
            "output": "/work/fatovcf",
        }
    ) == (
        "ln -s aligned.fa /work/fatovcf/in.fa && faToVcf /work/fatovcf/in.fa /work/fatovcf/out.vcf "
        "-ref=sample3 -ambiguousToN '-excludeFile=excluded samples.txt' -maxDiff=3 '-maskSites=mask sites.vcf' "
        "-windowSize=7 -minAmbigInWindow=3 -includeNoAltN -minAc=1 -minAf=0.1 -startOffset=1 "
        "-includeRef -noGenotypes -vcfChrom=sample1"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "fatovcf" / "out.vcf",
    ]


def test_fatovcf_validates_required_inputs_modes_and_numeric_options() -> None:
    node_class = _node_class("fatovcf")

    assert node_class.VALIDATE_INPUTS({}) == "in_fasta is required"
    assert node_class.VALIDATE_INPUTS({"in_fasta": "alignment.fa", "refSeq": "bad"}) == (
        "refSeq must be one of: , customRef"
    )
    assert node_class.VALIDATE_INPUTS({"in_fasta": "alignment.fa", "refSeq": "customRef"}) == (
        "ref is required when refSeq is customRef"
    )
    assert node_class.VALIDATE_INPUTS({"in_fasta": "alignment.fa", "ambiguous": "-bad"}) == (
        "ambiguous must be one of: , -ambiguousToN, -resolveAmbiguous"
    )
    assert node_class.VALIDATE_INPUTS({"in_fasta": "alignment.fa", "maxDiff": -1}) == (
        "maxDiff must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"in_fasta": "alignment.fa", "windowSize": -1}) == (
        "windowSize must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"in_fasta": "alignment.fa", "minAmbigInWindow": 0}) == (
        "minAmbigInWindow must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"in_fasta": "alignment.fa", "minAc": -1}) == (
        "minAc must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"in_fasta": "alignment.fa", "minAf": -0.1}) == (
        "minAf must be between 0.0 and 1.0"
    )
    assert node_class.VALIDATE_INPUTS({"in_fasta": "alignment.fa", "minAf": 1.1}) == (
        "minAf must be between 0.0 and 1.0"
    )
    assert node_class.VALIDATE_INPUTS({"in_fasta": "alignment.fa", "startOffset": -1}) == (
        "startOffset must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"in_fasta": "alignment.fa"}) is True
    assert node_class.VALIDATE_INPUTS({"in_fasta": "alignment.fa", "refSeq": "customRef", "ref": "sample3"}) is True


def test_ucsc_maffilter_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["ucsc_maffilter"]

    assert info["display_name"] == "mafFilter"
    assert info["category"] == "genomics"
    assert info["description"] == "Filter UCSC MAF alignment blocks by size, score, species, and component criteria."
    assert info["output"] == ["FILE", "FILE"]
    assert info["output_name"] == ["output_maf", "rejected_maf"]
    assert info["required_executables"] == ["mafFilter"]
    assert info["required_conda_packages"] == ["ucsc-maffilter"]
    assert info["documentation_url"] == "https://github.com/ucscGenomeBrowser/kent/blob/master/src/hg/ratStuff/mafFilter/mafFilter.c"
    assert info["citation_dois"] == ["10.1093/bib/bbs038"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bib/bbs038"]
    assert "UCSC genome browser" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "MAF block filter" in info["search_aliases"]
    assert info["input"]["required"]["input_maf"][0] == "FILE"
    assert info["input"]["optional"]["tolerate"][0] == "BOOLEAN"
    assert info["input"]["optional"]["minCol"][1]["default"] == 1
    assert info["input"]["optional"]["minRow"][1]["default"] == 2
    assert info["input"]["optional"]["maxRow"][1]["default"] == 100
    assert info["input"]["optional"]["factor_enabled"][1]["options"] == ["no", "yes"]
    assert info["input"]["optional"]["minFactor"][1]["default"] == 5
    assert info["input"]["optional"]["minScore"][0] == "FLOAT"
    assert info["input"]["optional"]["reject"][0] == "BOOLEAN"
    assert info["input"]["optional"]["needComp"][0] == "STRING"
    assert info["input"]["optional"]["overlap"][0] == "BOOLEAN"
    assert info["input"]["optional"]["componentFilter"][0] == "FILE"
    assert info["input"]["optional"]["speciesFilter"][0] == "FILE"


def test_ucsc_maffilter_renders_threshold_filters_reject_output_and_plans_outputs(tmp_path: Path) -> None:
    node_class = _node_class("ucsc_maffilter")

    assert node_class.render_command(
        {
            "input_maf": "alignment input.maf",
            "output": "/work/ucsc_maffilter",
        }
    ) == (
        "mafFilter -minCol=1 -minRow=2 -maxRow=100 'alignment input.maf' "
        "> /work/ucsc_maffilter/output.maf"
    )
    assert node_class.render_command(
        {
            "input_maf": "filter_in.maf",
            "tolerate": True,
            "minCol": 10,
            "minRow": 3,
            "maxRow": 8,
            "factor_enabled": "yes",
            "minFactor": 6,
            "reject": True,
            "needComp": "human.chr1",
            "overlap": True,
            "componentFilter": "component filter.txt",
            "speciesFilter": "species filter.txt",
            "output": "/work/ucsc_maffilter",
        }
    ) == (
        "mafFilter -tolerate -minCol=10 -minRow=3 -maxRow=8 -factor -minFactor=6 "
        "-reject=/work/ucsc_maffilter/rejected.maf -needComp=human.chr1 -overlap "
        "'-componentFilter=component filter.txt' '-speciesFilter=species filter.txt' filter_in.maf "
        "> /work/ucsc_maffilter/output.maf"
    )
    assert node_class.render_command(
        {
            "input_maf": "filter_in.maf",
            "minScore": 500.5,
            "output": "/work/ucsc_maffilter",
        }
    ) == "mafFilter -minCol=1 -minRow=2 -maxRow=100 -minScore=500.5 filter_in.maf > /work/ucsc_maffilter/output.maf"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ucsc_maffilter" / "output.maf",
    ]
    assert node_class.PLAN_OUTPUTS({"reject": True}, tmp_path) == [
        tmp_path / "ucsc_maffilter" / "output.maf",
        tmp_path / "ucsc_maffilter" / "rejected.maf",
    ]


def test_ucsc_maffilter_validates_required_input_thresholds_and_score_modes() -> None:
    node_class = _node_class("ucsc_maffilter")

    assert node_class.VALIDATE_INPUTS({}) == "input_maf is required"
    assert node_class.VALIDATE_INPUTS({"input_maf": "input.maf", "minCol": 0}) == (
        "minCol must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_maf": "input.maf", "minRow": 0}) == (
        "minRow must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_maf": "input.maf", "maxRow": 0}) == (
        "maxRow must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_maf": "input.maf", "factor_enabled": "bad"}) == (
        "factor_enabled must be one of: no, yes"
    )
    assert node_class.VALIDATE_INPUTS({"input_maf": "input.maf", "factor_enabled": "yes", "minFactor": -1}) == (
        "minFactor must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"input_maf": "input.maf", "factor_enabled": "yes", "minScore": 500}) == (
        "minScore cannot be used when factor_enabled is yes"
    )
    # Block scores are signed, so a negative threshold is a normal request.
    assert node_class.VALIDATE_INPUTS({"input_maf": "input.maf", "minScore": -1}) is True
    assert node_class.VALIDATE_INPUTS({"input_maf": "input.maf"}) is True
    assert node_class.VALIDATE_INPUTS({"input_maf": "input.maf", "factor_enabled": "yes", "minFactor": 5}) is True


def test_ucsc_maffetch_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["ucsc_maffetch"]

    assert info["display_name"] == "mafFetch"
    assert info["category"] == "genomics"
    assert info["description"] == "Fetch UCSC MAF records overlapping BED regions from an indexed UCSC table."
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["mafFetch"]
    assert info["required_conda_packages"] == ["ucsc-maffetch"]
    assert info["documentation_url"] == "https://github.com/ucscGenomeBrowser/kent/blob/master/src/hg/mouseStuff/mafFetch/mafFetch.c"
    assert info["citation_dois"] == ["10.1093/bib/bbs038"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bib/bbs038"]
    assert "UCSC genome browser" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "MAF indexed lookup" in info["search_aliases"]
    assert info["input"]["required"]["bed_file"][0] == "BED"
    assert info["input"]["required"]["genome"][0] == "STRING"
    assert info["input"]["required"]["track"][0] == "STRING"
    assert info["input"]["optional"]["ucsc_db_connection"][0] == "FILE"


def test_ucsc_maffetch_renders_galaxy_config_lookup_and_output(tmp_path: Path) -> None:
    node_class = _node_class("ucsc_maffetch")

    default_command = posix_command(node_class.render_command(
        {
            "bed_file": "mafFetch.bed",
            "genome": "hg19",
            "track": "multiz46way",
            "output": "/work/ucsc_maffetch",
        }
    ))
    _assert_staged_ucsc_command(default_command, "/work/ucsc_maffetch", "mafFetch")
    assert default_command.endswith(
        "mafFetch hg19 multiz46way mafFetch.bed /work/ucsc_maffetch/out.maf"
    )
    custom_command = posix_command(node_class.render_command(
        {
            "bed_file": "coding regions.bed",
            "genome": "hg38",
            "track": "multiz100way",
            "ucsc_db_connection": "custom hg.conf",
            "output": "/work/ucsc_maffetch",
        }
    ))
    _assert_staged_ucsc_command(custom_command, "/work/ucsc_maffetch", "mafFetch")
    assert "cp 'custom hg.conf' /work/ucsc_maffetch/ucsc-home/.hg.conf" in custom_command
    assert custom_command.endswith(
        "mafFetch hg38 multiz100way 'coding regions.bed' /work/ucsc_maffetch/out.maf"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ucsc_maffetch" / "out.maf",
    ]


def test_ucsc_maffetch_validates_required_inputs() -> None:
    node_class = _node_class("ucsc_maffetch")

    assert node_class.VALIDATE_INPUTS({}) == "bed_file is required"
    assert node_class.VALIDATE_INPUTS({"bed_file": "regions.bed"}) == "genome is required"
    assert node_class.VALIDATE_INPUTS({"bed_file": "regions.bed", "genome": "hg19"}) == "track is required"
    assert node_class.VALIDATE_INPUTS({"bed_file": "regions.bed", "genome": "hg19", "track": "multiz46way"}) is True


def test_ucsc_mafaddirows_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["ucsc_mafaddirows"]

    assert info["display_name"] == "mafAddIRows"
    assert info["category"] == "genomics"
    assert info["description"] == "Add UCSC MAF i rows or N/dash sequence rows using a twoBit reference."
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["output_maf"]
    assert info["required_executables"] == ["mafAddIRows"]
    assert info["required_conda_packages"] == ["ucsc-mafaddirows"]
    assert info["documentation_url"] == "https://github.com/ucscGenomeBrowser/kent/blob/master/src/hg/ratStuff/mafAddIRows/mafAddIRows.c"
    assert info["citation_dois"] == ["10.1093/bib/bbs038"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bib/bbs038"]
    assert "UCSC genome browser" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "MAF i rows" in info["search_aliases"]
    assert info["input"]["required"]["input_maf"][0] == "FILE"
    assert info["input"]["required"]["twoBitFile"][0] == "FILE"
    assert info["input"]["optional"]["nBeds"][1]["multiple"] is True
    assert info["input"]["optional"]["addN"][0] == "BOOLEAN"
    assert info["input"]["optional"]["addDash"][0] == "BOOLEAN"


def test_ucsc_mafaddirows_renders_flags_nbed_links_and_output(tmp_path: Path) -> None:
    node_class = _node_class("ucsc_mafaddirows")

    assert node_class.render_command(
        {
            "input_maf": "mafIn.maf",
            "twoBitFile": "ref.2bit",
            "addN": True,
            "output": "/work/ucsc_mafaddirows",
        }
    ) == "mafAddIRows mafIn.maf ref.2bit /work/ucsc_mafaddirows/output.maf -addN"
    command = node_class.render_command(
        {
            "input_maf": "input align.maf",
            "twoBitFile": "reference genome.2bit",
            "nBeds": ["gorGor3.bed", "hg38 regions.bed", "panTro4.bed"],
            "nBed_element_identifiers": ["gorGor3.bed", "hg38 regions.bed", "panTro4.bed"],
            "addDash": True,
            "output": "/work/ucsc_mafaddirows",
        }
    )
    assert "ln -s gorGor3.bed /work/ucsc_mafaddirows/gorGor3.bed" in command
    assert "ln -s 'hg38 regions.bed' /work/ucsc_mafaddirows/hg38_regions.bed" in command
    assert "echo panTro4.bed >> /work/ucsc_mafaddirows/bed.txt" in command
    assert command.endswith(
        "mafAddIRows 'input align.maf' 'reference genome.2bit' /work/ucsc_mafaddirows/output.maf "
        "-nBeds=/work/ucsc_mafaddirows/bed.txt -addDash"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ucsc_mafaddirows" / "output.maf",
    ]


def test_ucsc_mafaddirows_validates_required_inputs_and_modes() -> None:
    node_class = _node_class("ucsc_mafaddirows")

    assert node_class.VALIDATE_INPUTS({}) == "input_maf is required"
    assert node_class.VALIDATE_INPUTS({"input_maf": "input.maf"}) == "twoBitFile is required"
    assert node_class.VALIDATE_INPUTS({"input_maf": "input.maf", "twoBitFile": "ref.2bit", "addN": True, "addDash": True}) == (
        "addN and addDash cannot both be enabled"
    )
    assert node_class.VALIDATE_INPUTS({"input_maf": "input.maf", "twoBitFile": "ref.2bit"}) is True
    assert node_class.VALIDATE_INPUTS(
        {"input_maf": "input.maf", "twoBitFile": "ref.2bit", "nBeds": ["species.bed"], "addN": True}
    ) == "nBed_element_identifiers must provide one logical species filename for each nBeds file"
    assert node_class.VALIDATE_INPUTS(
        {
            "input_maf": "input.maf",
            "twoBitFile": "ref.2bit",
            "nBeds": ["species.bed"],
            "nBed_element_identifiers": ["species.bed"],
            "addN": True,
        }
    ) is True


def test_ucsc_maffrag_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["ucsc_maffrag"]

    assert info["display_name"] == "mafFrag"
    assert info["category"] == "genomics"
    assert info["description"] == "Extract UCSC MAF sequences for one genomic region from a database track."
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["mafFrag"]
    assert info["required_conda_packages"] == ["ucsc-maffrag"]
    assert info["documentation_url"] == "https://github.com/ucscGenomeBrowser/kent/blob/master/src/hg/ratStuff/mafFrag/mafFrag.c"
    assert info["citation_dois"] == ["10.1093/bib/bbs038"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bib/bbs038"]
    assert "UCSC genome browser" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "MAF region extract" in info["search_aliases"]
    assert info["input"]["required"]["genome"][0] == "STRING"
    assert info["input"]["required"]["track"][0] == "STRING"
    assert info["input"]["required"]["chrom"][0] == "STRING"
    assert info["input"]["required"]["start"][1]["min"] == 0
    assert info["input"]["required"]["end"][1]["min"] == 1
    assert info["input"]["required"]["strand"][1]["options"] == [".", "+", "-"]
    assert info["input"]["optional"]["ucsc_db_connection"][0] == "FILE"
    assert info["input"]["optional"]["outName"][0] == "STRING"


def test_ucsc_maffrag_renders_region_lookup_outname_and_output(tmp_path: Path) -> None:
    node_class = _node_class("ucsc_maffrag")

    default_command = posix_command(node_class.render_command(
        {
            "genome": "hg19",
            "track": "multiz46way",
            "chrom": "chr17",
            "start": 7578370,
            "end": 7578400,
            "strand": "+",
            "output": "/work/ucsc_maffrag",
        }
    ))
    assert default_command.startswith("touch /work/ucsc_maffrag/out.maf && ")
    _assert_staged_ucsc_command(default_command, "/work/ucsc_maffrag", "mafFrag")
    assert default_command.endswith(
        "mafFrag hg19 multiz46way chr17 7578370 7578400 + /work/ucsc_maffrag/out.maf"
    )
    custom_command = posix_command(node_class.render_command(
        {
            "genome": "hg38",
            "track": "multiz100way",
            "chrom": "chr1",
            "start": 100,
            "end": 200,
            "strand": ".",
            "outName": "custom region",
            "ucsc_db_connection": "custom hg.conf",
            "output": "/work/ucsc_maffrag",
        }
    ))
    assert custom_command.startswith("touch /work/ucsc_maffrag/out.maf && ")
    _assert_staged_ucsc_command(custom_command, "/work/ucsc_maffrag", "mafFrag")
    assert "cp 'custom hg.conf' /work/ucsc_maffrag/ucsc-home/.hg.conf" in custom_command
    assert custom_command.endswith(
        "mafFrag hg38 multiz100way chr1 100 200 . /work/ucsc_maffrag/out.maf '-outName=custom region'"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ucsc_maffrag" / "out.maf",
    ]


def test_ucsc_maffrag_validates_required_inputs_coordinates_and_strand() -> None:
    node_class = _node_class("ucsc_maffrag")

    assert node_class.VALIDATE_INPUTS({}) == "genome is required"
    assert node_class.VALIDATE_INPUTS({"genome": "hg19"}) == "track is required"
    assert node_class.VALIDATE_INPUTS({"genome": "hg19", "track": "multiz46way"}) == "chrom is required"
    assert node_class.VALIDATE_INPUTS({"genome": "hg19", "track": "multiz46way", "chrom": "chr17"}) == (
        "start is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"genome": "hg19", "track": "multiz46way", "chrom": "chr17", "start": 10}
    ) == "end is required"
    assert node_class.VALIDATE_INPUTS(
        {"genome": "hg19", "track": "multiz46way", "chrom": "chr17", "start": 10, "end": 20, "strand": "x"}
    ) == "strand must be one of: ., +, -"
    assert node_class.VALIDATE_INPUTS(
        {"genome": "hg19", "track": "multiz46way", "chrom": "chr17", "start": -1, "end": 20}
    ) == "start must be greater than or equal to 0"
    assert node_class.VALIDATE_INPUTS(
        {"genome": "hg19", "track": "multiz46way", "chrom": "chr17", "start": 20, "end": 20}
    ) == "end must be greater than start"
    assert node_class.VALIDATE_INPUTS(
        {"genome": "hg19", "track": "multiz46way", "chrom": "chr17", "start": "left", "end": 20}
    ) == "start must be an integer"
    assert node_class.VALIDATE_INPUTS(
        {"genome": "hg19", "track": "multiz46way", "chrom": "chr17", "start": 10, "end": "right"}
    ) == "end must be an integer"
    assert node_class.VALIDATE_INPUTS(
        {"genome": "hg19", "track": "multiz46way", "chrom": "chr17", "start": 10, "end": 20}
    ) is True


def test_ucsc_maffrags_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["ucsc_maffrags"]

    assert info["display_name"] == "mafFrags"
    assert info["category"] == "genomics"
    assert info["description"] == "Extract UCSC MAF alignments for multiple BED regions from a database track."
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["mafFrags"]
    assert info["required_conda_packages"] == ["ucsc-maffrags"]
    assert info["documentation_url"] == "https://github.com/ucscGenomeBrowser/kent/blob/master/src/hg/ratStuff/mafFrags/mafFrags.c"
    assert info["citation_dois"] == ["10.1093/bib/bbs038"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bib/bbs038"]
    assert "UCSC genome browser" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "BED region MAF extraction" in info["search_aliases"]
    assert info["input"]["required"]["bed_file"][0] == "BED"
    assert info["input"]["required"]["genome"][0] == "STRING"
    assert info["input"]["required"]["track"][0] == "STRING"
    assert info["input"]["optional"]["bed12"][0] == "BOOLEAN"
    assert info["input"]["optional"]["thickOnly"][0] == "BOOLEAN"
    assert info["input"]["optional"]["meFirst"][0] == "BOOLEAN"
    assert info["input"]["optional"]["txStarts"][0] == "BOOLEAN"
    assert info["input"]["optional"]["refCoords"][0] == "BOOLEAN"
    assert info["input"]["optional"]["orgs"][0] == "TXT"
    assert info["input"]["optional"]["ucsc_db_connection"][0] == "FILE"


def test_ucsc_maffrags_renders_default_flags_orgs_and_output(tmp_path: Path) -> None:
    node_class = _node_class("ucsc_maffrags")

    default_command = posix_command(node_class.render_command(
        {
            "bed_file": "mafFrag_in.bed",
            "genome": "hg19",
            "track": "multiz46way",
            "output": "/work/ucsc_maffrags",
        }
    ))
    _assert_staged_ucsc_command(default_command, "/work/ucsc_maffrags", "mafFrags")
    assert default_command.endswith(
        "mafFrags hg19 multiz46way mafFrag_in.bed /work/ucsc_maffrags/out.maf"
    )
    custom_command = posix_command(node_class.render_command(
        {
            "bed_file": "regions bed12.bed",
            "genome": "hg38",
            "track": "multiz100way",
            "bed12": True,
            "thickOnly": True,
            "meFirst": True,
            "orgs": "species order.txt",
            "ucsc_db_connection": "custom hg.conf",
            "output": "/work/ucsc_maffrags",
        }
    ))
    _assert_staged_ucsc_command(custom_command, "/work/ucsc_maffrags", "mafFrags")
    assert "cp 'custom hg.conf' /work/ucsc_maffrags/ucsc-home/.hg.conf" in custom_command
    assert custom_command.endswith(
        "mafFrags hg38 multiz100way 'regions bed12.bed' -bed12 -thickOnly -meFirst "
        "'-orgs=species order.txt' /work/ucsc_maffrags/out.maf"
    )
    flags_command = posix_command(node_class.render_command(
        {
            "bed_file": "regions.bed",
            "genome": "hg38",
            "track": "multiz100way",
            "txStarts": True,
            "refCoords": True,
            "output": "/work/ucsc_maffrags",
        }
    ))
    _assert_staged_ucsc_command(flags_command, "/work/ucsc_maffrags", "mafFrags")
    assert flags_command.endswith(
        "mafFrags hg38 multiz100way regions.bed -txStarts -refCoords /work/ucsc_maffrags/out.maf"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ucsc_maffrags" / "out.maf",
    ]


def test_ucsc_maffrags_validates_required_inputs_and_bed12_incompatible_options() -> None:
    node_class = _node_class("ucsc_maffrags")

    assert node_class.VALIDATE_INPUTS({}) == "bed_file is required"
    assert node_class.VALIDATE_INPUTS({"bed_file": "regions.bed"}) == "genome is required"
    assert node_class.VALIDATE_INPUTS({"bed_file": "regions.bed", "genome": "hg19"}) == "track is required"
    assert node_class.VALIDATE_INPUTS(
        {"bed_file": "regions.bed", "genome": "hg19", "track": "multiz46way", "bed12": True, "refCoords": True}
    ) == "bed12 cannot be combined with txStarts or refCoords"
    assert node_class.VALIDATE_INPUTS(
        {"bed_file": "regions.bed", "genome": "hg19", "track": "multiz46way", "bed12": True, "txStarts": True}
    ) == "bed12 cannot be combined with txStarts or refCoords"
    assert node_class.VALIDATE_INPUTS(
        {"bed_file": "regions.bed", "genome": "hg19", "track": "multiz46way", "txStarts": True, "refCoords": True}
    ) is True
    assert node_class.VALIDATE_INPUTS({"bed_file": "regions.bed", "genome": "hg19", "track": "multiz46way"}) is True


def test_ucsc_mafgene_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["ucsc_mafgene"]

    assert info["display_name"] == "mafGene"
    assert info["category"] == "genomics"
    assert info["description"] == "Extract FASTA protein or nucleotide alignments from UCSC MAF and genePred inputs."
    assert info["output"] == ["FASTA"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["mafGene"]
    assert info["required_conda_packages"] == ["ucsc-mafgene"]
    assert info["documentation_url"] == "https://github.com/ucscGenomeBrowser/kent/blob/master/src/hg/ratStuff/mafGene/mafGene.c"
    assert info["citation_dois"] == ["10.1093/bib/bbs038"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bib/bbs038"]
    assert "UCSC genome browser" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "genePred protein alignments" in info["search_aliases"]
    assert info["input"]["required"]["twoBitFile"][0] == "FILE"
    assert info["input"]["required"]["db_name"][0] == "STRING"
    assert info["input"]["required"]["maf_file"][0] == "FILE"
    assert info["input"]["required"]["genepred_file"][0] == "FILE"
    assert info["input"]["required"]["species_list"][0] == "FILE"
    assert info["input"]["optional"]["selection_type"][1]["options"] == ["all", "single", "list", "bed", "chrom"]
    assert info["input"]["optional"]["gene_name"][0] == "STRING"
    assert info["input"]["optional"]["gene_list"][0] == "FILE"
    assert info["input"]["optional"]["gene_beds"][0] == "BED"
    assert info["input"]["optional"]["chrom"][0] == "STRING"
    assert info["input"]["optional"]["useFile"][0] == "BOOLEAN"
    assert info["input"]["optional"]["delay"][1]["min"] == 0
    assert info["input"]["optional"]["ucsc_db_connection"][0] == "FILE"


def test_ucsc_mafgene_renders_default_single_and_bed_selection_commands(tmp_path: Path) -> None:
    node_class = _node_class("ucsc_mafgene")

    default_command = posix_command(node_class.render_command(
        {
            "twoBitFile": "sacCer3.2bit",
            "db_name": "sacCer3",
            "maf_file": "sacCer3.bigMaf",
            "genepred_file": "sgdGene.gp",
            "species_list": "species.lst",
            "output": "/work/ucsc_mafgene",
        }
    ))
    assert "ln -s sacCer3.2bit /work/ucsc_mafgene/input.2bit" in default_command
    assert "ln -s sacCer3.bigMaf /work/ucsc_mafgene/input.bigMaf" in default_command
    assert "ln -s sgdGene.gp /work/ucsc_mafgene/input.gp" in default_command
    _assert_staged_ucsc_command(default_command, "/work/ucsc_mafgene", "mafGene")
    assert default_command.endswith(
        "mafGene -twoBit=/work/ucsc_mafgene/input.2bit sacCer3 /work/ucsc_mafgene/input.bigMaf "
        "/work/ucsc_mafgene/input.gp species.lst /work/ucsc_mafgene/output.fasta -useFile"
    )
    single_command = posix_command(node_class.render_command(
        {
            "twoBitFile": "reference genome.2bit",
            "db_name": "hg38",
            "maf_file": "alignment big maf.bigMaf",
            "genepred_file": "known genes.gp",
            "species_list": "species order.txt",
            "selection_type": "single",
            "gene_name": "TP53",
            "exons": True,
            "noTrans": True,
            "uniqAA": True,
            "includeUtr": True,
            "noDash": True,
            "delay": 2,
            "ucsc_db_connection": "custom hg.conf",
            "output": "/work/ucsc_mafgene",
        }
    ))
    assert "ln -s 'reference genome.2bit' /work/ucsc_mafgene/input.2bit" in single_command
    assert "ln -s 'alignment big maf.bigMaf' /work/ucsc_mafgene/input.bigMaf" in single_command
    assert "-v want=TP53 " in single_command
    assert "'known genes.gp' > /work/ucsc_mafgene/input.gp" in single_command
    assert "-geneName" not in single_command
    _assert_staged_ucsc_command(single_command, "/work/ucsc_mafgene", "mafGene")
    assert "cp 'custom hg.conf' /work/ucsc_mafgene/ucsc-home/.hg.conf" in single_command
    assert single_command.endswith(
        "mafGene -twoBit=/work/ucsc_mafgene/input.2bit hg38 /work/ucsc_mafgene/input.bigMaf "
        "/work/ucsc_mafgene/input.gp 'species order.txt' /work/ucsc_mafgene/output.fasta "
        "-exons -noTrans -uniqAA -includeUtr -noDash -useFile -delay=2"
    )
    bed_command = posix_command(node_class.render_command(
        {
            "twoBitFile": "hg38.2bit",
            "db_name": "hg38",
            "maf_file": "multiz100way",
            "genepred_file": "knownGene",
            "species_list": "species.lst",
            "selection_type": "bed",
            "gene_beds": "genes regions.bed",
            "output": "/work/ucsc_mafgene",
        }
    ))
    _assert_staged_ucsc_command(bed_command, "/work/ucsc_mafgene", "mafGene")
    assert bed_command.endswith(
        "mafGene -twoBit=/work/ucsc_mafgene/input.2bit hg38 /work/ucsc_mafgene/input.bigMaf "
        "/work/ucsc_mafgene/input.gp species.lst /work/ucsc_mafgene/output.fasta -useFile"
    )
    assert "'genes regions.bed' knownGene > /work/ucsc_mafgene/input.gp" in bed_command
    assert "-geneBeds" not in bed_command

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ucsc_mafgene" / "output.fasta",
    ]


def test_ucsc_mafgene_validates_required_inputs_selection_modes_and_options() -> None:
    node_class = _node_class("ucsc_mafgene")

    assert node_class.VALIDATE_INPUTS({}) == "twoBitFile is required"
    assert node_class.VALIDATE_INPUTS({"twoBitFile": "ref.2bit"}) == "db_name is required"
    assert node_class.VALIDATE_INPUTS({"twoBitFile": "ref.2bit", "db_name": "hg38"}) == "maf_file is required"
    assert node_class.VALIDATE_INPUTS({"twoBitFile": "ref.2bit", "db_name": "hg38", "maf_file": "maf.bigMaf"}) == (
        "genepred_file is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"twoBitFile": "ref.2bit", "db_name": "hg38", "maf_file": "maf.bigMaf", "genepred_file": "genes.gp"}
    ) == "species_list is required"
    base = {
        "twoBitFile": "ref.2bit",
        "db_name": "hg38",
        "maf_file": "maf.bigMaf",
        "genepred_file": "genes.gp",
        "species_list": "species.lst",
    }
    assert node_class.VALIDATE_INPUTS({**base, "selection_type": "bad"}) == (
        "selection_type must be one of: all, single, list, bed, chrom"
    )
    assert node_class.VALIDATE_INPUTS({**base, "selection_type": "single"}) == (
        "gene_name is required when selection_type is single"
    )
    assert node_class.VALIDATE_INPUTS({**base, "selection_type": "list"}) == (
        "gene_list is required when selection_type is list"
    )
    assert node_class.VALIDATE_INPUTS({**base, "selection_type": "bed"}) == (
        "gene_beds is required when selection_type is bed"
    )
    assert node_class.VALIDATE_INPUTS({**base, "selection_type": "chrom"}) == (
        "chrom is required when selection_type is chrom"
    )
    assert node_class.VALIDATE_INPUTS({**base, "includeUtr": True}) == "includeUtr requires noTrans"
    assert node_class.VALIDATE_INPUTS({**base, "delay": -1}) == "delay must be greater than or equal to 0"
    assert node_class.VALIDATE_INPUTS({**base, "delay": "slow"}) == "delay must be an integer"
    assert node_class.VALIDATE_INPUTS(base) is True
    assert node_class.VALIDATE_INPUTS({**base, "selection_type": "chrom", "chrom": "chr1", "includeUtr": True, "noTrans": True}) is True


def test_gtftobed12_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["gtftobed12"]

    assert info["display_name"] == "Convert GTF to BED12"
    assert info["category"] == "genomics"
    assert info["description"] == "Convert a GTF gene annotation to blocked BED12 using UCSC gtfToGenePred and genePredToBed."
    assert info["output"] == ["BED", "TSV"]
    assert info["output_name"] == ["bed_file", "transcript_info_file"]
    assert info["required_executables"] == ["gtfToGenePred", "genePredToBed"]
    assert info["required_conda_packages"] == ["ucsc-gtftogenepred", "ucsc-genepredtobed"]
    assert info["documentation_url"] == "https://github.com/ucscGenomeBrowser/kent/blob/master/src/hg/utils/gtfToGenePred/gtfToGenePred.c"
    assert info["citation_dois"] == ["10.1101/gr.229102"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/gr.229102"]
    assert "Human Genome Browser at UCSC" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "GTF to BED12" in info["search_aliases"]
    assert info["input"]["required"]["gtf_file"][0] == "GTF"
    assert info["input"]["optional"]["advanced_options_selector"][1]["options"] == ["default", "advanced"]
    assert info["input"]["optional"]["sourcePrefixes"][1]["multiple"] is True
    assert info["input"]["optional"]["ignoreGroupsWithoutExons"][0] == "BOOLEAN"
    assert info["input"]["optional"]["simple"][0] == "BOOLEAN"
    assert info["input"]["optional"]["allErrors"][0] == "BOOLEAN"
    assert info["input"]["optional"]["impliedStopAfterCds"][0] == "BOOLEAN"
    assert info["input"]["optional"]["includeVersion"][0] == "BOOLEAN"
    assert info["input"]["optional"]["infoOut"][0] == "BOOLEAN"


def test_gtftobed12_renders_default_and_advanced_commands_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("gtftobed12")

    assert node_class.render_command(
        {
            "gtf_file": "genes.gtf",
            "output": "/work/gtftobed12",
        }
    ) == "gtfToGenePred genes.gtf /work/gtftobed12/temp.genePred && genePredToBed /work/gtftobed12/temp.genePred /work/gtftobed12/converted.bed"
    assert node_class.render_command(
        {
            "gtf_file": "annotation file.gtf",
            "advanced_options_selector": "advanced",
            "sourcePrefixes": ["hav", "ens gene"],
            "ignoreGroupsWithoutExons": True,
            "allErrors": True,
            "impliedStopAfterCds": True,
            "includeVersion": True,
            "infoOut": True,
            "output": "/work/gtftobed12",
        }
    ) == (
        "gtfToGenePred -ignoreGroupsWithoutExons -allErrors -impliedStopAfterCds "
        "-includeVersion -infoOut=/work/gtftobed12/transcript_info.tsv -sourcePrefix=hav "
        "'-sourcePrefix=ens gene' 'annotation file.gtf' /work/gtftobed12/temp.genePred && "
        "genePredToBed /work/gtftobed12/temp.genePred /work/gtftobed12/converted.bed"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "gtftobed12" / "converted.bed",
    ]
    assert node_class.PLAN_OUTPUTS({"advanced_options_selector": "advanced", "infoOut": True}, tmp_path) == [
        tmp_path / "gtftobed12" / "converted.bed",
        tmp_path / "gtftobed12" / "transcript_info.tsv",
    ]


def test_gtftobed12_validates_required_inputs_selector_and_source_prefixes() -> None:
    node_class = _node_class("gtftobed12")

    assert node_class.VALIDATE_INPUTS({}) == "gtf_file is required"
    assert node_class.VALIDATE_INPUTS({"gtf_file": "genes.gtf", "advanced_options_selector": "bad"}) == (
        "advanced_options_selector must be one of: default, advanced"
    )
    assert node_class.VALIDATE_INPUTS(
        {"gtf_file": "genes.gtf", "advanced_options_selector": "default", "sourcePrefixes": ["hav"]}
    ) == "sourcePrefixes can only be used when advanced_options_selector is advanced"
    assert node_class.VALIDATE_INPUTS(
        {"gtf_file": "genes.gtf", "advanced_options_selector": "advanced", "sourcePrefixes": ["hav", " "]}
    ) == "sourcePrefixes cannot contain blank values"
    assert node_class.VALIDATE_INPUTS({"gtf_file": "genes.gtf"}) is True
    assert node_class.VALIDATE_INPUTS(
        {"gtf_file": "genes.gtf", "advanced_options_selector": "advanced", "sourcePrefixes": ["hav"]}
    ) is True


def test_ucsc_mafcoverage_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["ucsc_mafcoverage"]

    assert info["display_name"] == "mafCoverage"
    assert info["category"] == "genomics"
    assert info["description"] == "Analyse chromosome and genome-wide coverage from sorted UCSC MAF alignments."
    assert info["output"] == ["TXT"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["mafCoverage"]
    assert info["required_conda_packages"] == ["ucsc-mafcoverage"]
    assert info["documentation_url"] == "https://github.com/ucscGenomeBrowser/kent/blob/master/src/hg/mouseStuff/mafCoverage/mafCoverage.c"
    assert info["citation_dois"] == ["10.1093/bib/bbs038"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bib/bbs038"]
    assert "UCSC genome browser" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "MAF coverage" in info["search_aliases"]
    assert info["input"]["required"]["maf_file"][0] == "FILE"
    assert info["input"]["required"]["genome"][0] == "STRING"
    assert info["input"]["optional"]["restrict_select"][1]["default"] == "no"
    assert info["input"]["optional"]["restrict_select"][1]["options"] == ["no", "yes"]
    assert info["input"]["optional"]["restrict_bed"][0] == "BED"
    assert info["input"]["optional"]["count"][1]["default"] == ""
    assert info["input"]["optional"]["ucsc_db_connection"][0] == "FILE"


def test_ucsc_mafcoverage_renders_galaxy_config_count_restrict_and_output(tmp_path: Path) -> None:
    node_class = _node_class("ucsc_mafcoverage")

    default_command = posix_command(node_class.render_command(
        {
            "maf_file": "mafFetch output.maf",
            "genome": "hg19",
            "output": "/work/ucsc_mafcoverage",
        }
    ))
    _assert_staged_ucsc_command(default_command, "/work/ucsc_mafcoverage", "mafCoverage")
    assert default_command.endswith(
        "mafCoverage hg19 'mafFetch output.maf' > /work/ucsc_mafcoverage/coverage.txt"
    )
    custom_command = posix_command(node_class.render_command(
        {
            "maf_file": "mafFetch.maf",
            "genome": "hg38",
            "restrict_select": "yes",
            "restrict_bed": "coding regions.bed",
            "count": 2,
            "ucsc_db_connection": "custom hg.conf",
            "output": "/work/ucsc_mafcoverage",
        }
    ))
    _assert_staged_ucsc_command(custom_command, "/work/ucsc_mafcoverage", "mafCoverage")
    assert "cp 'custom hg.conf' /work/ucsc_mafcoverage/ucsc-home/.hg.conf" in custom_command
    assert custom_command.endswith(
        "mafCoverage hg38 mafFetch.maf '-restrict=coding regions.bed' -count=2 "
        "> /work/ucsc_mafcoverage/coverage.txt"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ucsc_mafcoverage" / "coverage.txt",
    ]


def test_ucsc_mafcoverage_validates_required_inputs_restrict_and_count() -> None:
    node_class = _node_class("ucsc_mafcoverage")

    assert node_class.VALIDATE_INPUTS({}) == "maf_file is required"
    assert node_class.VALIDATE_INPUTS({"maf_file": "input.maf"}) == "genome is required"
    assert node_class.VALIDATE_INPUTS({"maf_file": "input.maf", "genome": "hg19", "restrict_select": "bad"}) == (
        "restrict_select must be one of: no, yes"
    )
    assert node_class.VALIDATE_INPUTS({"maf_file": "input.maf", "genome": "hg19", "restrict_select": "yes"}) == (
        "restrict_bed is required when restrict_select is yes"
    )
    assert node_class.VALIDATE_INPUTS({"maf_file": "input.maf", "genome": "hg19", "count": 0}) == (
        "count must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"maf_file": "input.maf", "genome": "hg19", "count": "many"}) == (
        "count must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"maf_file": "input.maf", "genome": "hg19"}) is True
    assert node_class.VALIDATE_INPUTS(
        {"maf_file": "input.maf", "genome": "hg19", "restrict_select": "yes", "restrict_bed": "regions.bed", "count": 3}
    ) is True


def test_maftoaxt_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["maftoaxt"]

    assert info["display_name"] == "mafToAxt"
    assert info["category"] == "genomics"
    assert info["description"] == "Convert a UCSC MAF multiple-alignment file to AXT pairwise alignment format."
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["out"]
    assert info["required_executables"] == ["mafToAxt"]
    assert info["required_conda_packages"] == ["ucsc-maftoaxt"]
    assert info["documentation_url"] == "https://genome.ucsc.edu/goldenPath/help/axt.html"
    assert info["citation_dois"] == ["10.1093/bib/bbs038"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bib/bbs038"]
    assert "UCSC genome browser" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "MAF to AXT" in info["search_aliases"]
    assert info["input"]["required"]["in_maf"][0] == "FILE"
    assert info["input"]["required"]["querySeq"][0] == "STRING"
    assert info["input"]["optional"]["tarSeq"][1]["default"] == ""
    assert info["input"]["optional"]["tarSeq"][1]["options"] == ["", "customTar"]
    assert info["input"]["optional"]["stripDb"][0] == "BOOLEAN"


def test_maftoaxt_renders_default_and_custom_target_commands(tmp_path: Path) -> None:
    node_class = _node_class("maftoaxt")

    assert node_class.render_command(
        {
            "in_maf": "alignment input.maf",
            "querySeq": "panTro1",
            "output": "/work/maftoaxt",
        }
    ) == "mafToAxt 'alignment input.maf' first panTro1 /work/maftoaxt/out.axt"
    assert node_class.render_command(
        {
            "in_maf": "alignment input.maf",
            "tarSeq": "customTar",
            "targetSeq": "hg38",
            "querySeq": "panTro1",
            "stripDb": True,
            "output": "/work/maftoaxt",
        }
    ) == "mafToAxt 'alignment input.maf' hg38 panTro1 /work/maftoaxt/out.axt -stripDb"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "maftoaxt" / "out.axt",
    ]


def test_maftoaxt_validates_required_inputs_and_target_mode() -> None:
    node_class = _node_class("maftoaxt")

    assert node_class.VALIDATE_INPUTS({}) == "in_maf is required"
    assert node_class.VALIDATE_INPUTS({"in_maf": "input.maf"}) == "querySeq is required"
    assert node_class.VALIDATE_INPUTS({"in_maf": "input.maf", "querySeq": "panTro1", "tarSeq": "bad"}) == (
        "tarSeq must be one of: , customTar"
    )
    assert node_class.VALIDATE_INPUTS({"in_maf": "input.maf", "querySeq": "panTro1", "tarSeq": "customTar"}) == (
        "targetSeq is required when tarSeq is customTar"
    )
    assert node_class.VALIDATE_INPUTS({"in_maf": "input.maf", "querySeq": "panTro1"}) is True


def test_ucsc_chainantirepeat_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["ucsc_chainantirepeat"]

    assert info["display_name"] == "chainAntiRepeat"
    assert info["category"] == "genomics"
    assert info["description"] == "Remove UCSC chains that primarily represent repeats or degenerate DNA."
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["out"]
    assert info["required_executables"] == ["chainAntiRepeat"]
    assert info["required_conda_packages"] == ["ucsc-chainantirepeat"]
    assert info["documentation_url"] == "https://genome.ucsc.edu/goldenPath/help/chain.html"
    assert info["citation_dois"] == ["10.1093/bib/bbs038"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bib/bbs038"]
    assert "UCSC genome browser" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "degenerate DNA" in info["search_aliases"]
    assert info["input"]["required"]["in_target"][0] == "FILE"
    assert info["input"]["required"]["in_query"][0] == "FILE"
    assert info["input"]["required"]["in_chain"][0] == "FILE"
    assert info["input"]["optional"]["minScore"][0] == "INT"
    assert info["input"]["optional"]["noCheckScore"][0] == "INT"


def test_ucsc_chainantirepeat_renders_thresholds_and_output(tmp_path: Path) -> None:
    node_class = _node_class("ucsc_chainantirepeat")

    assert node_class.render_command(
        {
            "in_target": "hg38 chrM.twobit",
            "in_query": "mm39 chrM.twobit",
            "in_chain": "hg38.mm39.chain",
            "minScore": 5000,
            "noCheckScore": 200000,
            "output": "/work/ucsc_chainantirepeat",
        }
    ) == (
        "chainAntiRepeat 'hg38 chrM.twobit' 'mm39 chrM.twobit' hg38.mm39.chain "
        "/work/ucsc_chainantirepeat/out.chain -minScore=5000 -noCheckScore=200000"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "ucsc_chainantirepeat" / "out.chain",
    ]


def test_ucsc_chainantirepeat_validates_required_inputs_and_scores() -> None:
    node_class = _node_class("ucsc_chainantirepeat")

    assert node_class.VALIDATE_INPUTS({}) == "in_target is required"
    assert node_class.VALIDATE_INPUTS({"in_target": "target.2bit"}) == "in_query is required"
    assert node_class.VALIDATE_INPUTS({"in_target": "target.2bit", "in_query": "query.2bit"}) == (
        "in_chain is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"in_target": "target.2bit", "in_query": "query.2bit", "in_chain": "input.chain", "minScore": -1}
    ) == "minScore must be greater than or equal to 0"
    assert node_class.VALIDATE_INPUTS(
        {"in_target": "target.2bit", "in_query": "query.2bit", "in_chain": "input.chain", "noCheckScore": -1}
    ) == "noCheckScore must be greater than or equal to 0"
    assert node_class.VALIDATE_INPUTS({"in_target": "target.2bit", "in_query": "query.2bit", "in_chain": "input.chain"}) is True
