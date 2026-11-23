"""Research tools search and resolve papers across five keyless indexes.

The assistant grounds workflow designs in the literature without any API keys,
so these tools must parse each index's response shape (OpenAlex JSON, NCBI
JSON + XML, arXiv Atom XML, Europe PMC and ClinicalTrials.gov JSON) and route
identifiers to the right backend. One ``search_literature`` tool picks the
index with its ``source`` argument.
Network access is replaced with ``httpx.MockTransport`` and the per-host
throttle sleep is stubbed out, keeping the suite hermetic and fast.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from bionodulo.ai import research_tools
from bionodulo.ai.tools import ToolContext, aexecute_tool, get_tool


async def _no_sleep(seconds: float) -> None:
    return None


def _install_transport(monkeypatch: pytest.MonkeyPatch, handler) -> None:
    monkeypatch.setattr(research_tools, "_TRANSPORT", httpx.MockTransport(handler))
    monkeypatch.setattr(research_tools, "_SLEEP", _no_sleep)
    monkeypatch.setattr(research_tools, "_last_request_at", {})


def _json_response(payload: dict, status: int = 200) -> httpx.Response:
    return httpx.Response(status, content=json.dumps(payload), headers={"Content-Type": "application/json"})


_OPENALEX_WORK = {
    "id": "https://openalex.org/W2741809807",
    "title": "Moderated estimation of fold change and dispersion for RNA-seq data with DESeq2",
    "display_name": "Moderated estimation of fold change and dispersion for RNA-seq data with DESeq2",
    "authorships": [
        {"author": {"display_name": "Michael I Love"}},
        {"author": {"display_name": "Wolfgang Huber"}},
        {"author": {"display_name": "Simon Anders"}},
        {"author": {"display_name": "Fourth Author"}},
    ],
    "publication_year": 2014,
    "primary_location": {"source": {"display_name": "Genome Biology"}},
    "doi": "https://doi.org/10.1186/s13059-014-0550-8",
    "cited_by_count": 42000,
    "open_access": {"is_oa": True, "oa_url": "https://genomebiology.biomedcentral.com/track/pdf/10.1186/s13059-014-0550-8.pdf"},
    "abstract_inverted_index": {"Shrinkage": [0], "of": [1], "fold": [2], "change.": [3]},
    "referenced_works": ["https://openalex.org/W1", "https://openalex.org/W2"],
    "cited_by_api_url": "https://api.openalex.org/works?filter=cites:W2741809807",
}


@pytest.mark.asyncio
async def test_open_access_doi_excerpt_reads_methods_with_provenance(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/search"):
            assert request.url.params["query"] == "DOI:10.1186/s13059-014-0550-8"
            return _json_response({"resultList": {"result": [{
                "doi": "10.1186/s13059-014-0550-8", "pmcid": "PMC4302049",
                "isOpenAccess": "Y", "title": "DESeq2 methods paper",
            }]}})
        assert request.url.path.endswith("/PMC4302049/fullTextXML")
        return httpx.Response(200, text=(
            "<article><body><sec><title>Background</title><p>Intro.</p></sec>"
            "<sec><title>Materials and methods</title><p>Count matrix and sample design.</p></sec>"
            "</body></article>"
        ))

    _install_transport(monkeypatch, handler)
    result = await research_tools.open_access_excerpt_by_doi("10.1186/s13059-014-0550-8")
    assert result is not None
    assert result["source_url"] == "https://europepmc.org/articles/PMC4302049"
    assert "Count matrix and sample design" in result["full_text_excerpt"]
    assert "Intro" not in result["full_text_excerpt"]
    assert result["full_text_truncated"] is False


@pytest.mark.asyncio
async def test_open_access_doi_excerpt_does_not_fetch_closed_article(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return _json_response({"resultList": {"result": [{
            "doi": "10.1186/s13059-014-0550-8", "pmcid": "PMC4302049", "isOpenAccess": "N",
        }]}})

    _install_transport(monkeypatch, handler)
    assert await research_tools.open_access_excerpt_by_doi("10.1186/s13059-014-0550-8") is None
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_literature_search_happy_path(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.openalex.org"
        assert "from_publication_date" in str(request.url) and "2020-01-01" in str(request.url)
        return _json_response({"results": [_OPENALEX_WORK]})

    _install_transport(monkeypatch, handler)

    result = await research_tools._search_literature(
        ToolContext(), query="deseq2", source="openalex", max_results=5, year_from=2020)

    assert result["count"] == 1
    assert result["source"] == "openalex"
    assert result["year_from"] == 2020
    paper = result["results"][0]
    assert paper["title"].startswith("Moderated estimation")
    assert paper["authors"] == ["Michael I Love", "Wolfgang Huber", "Simon Anders"]  # first 3 only
    assert paper["year"] == 2014
    assert paper["venue"] == "Genome Biology"
    assert paper["doi"] == "10.1186/s13059-014-0550-8"
    assert paper["citation_count"] == 42000
    assert paper["open_access_pdf"].endswith(".pdf")
    assert paper["abstract"] == "Shrinkage of fold change."  # rebuilt from the inverted index


@pytest.mark.asyncio
async def test_literature_search_empty_and_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_transport(monkeypatch, lambda request: _json_response({"results": []}))
    result = await research_tools._search_literature(ToolContext(), query="nothing", source="openalex")
    assert result == {"source": "openalex", "query": "nothing", "results": [], "count": 0}

    _install_transport(monkeypatch, lambda request: httpx.Response(500, text="boom"))
    result = await research_tools._search_literature(ToolContext(), query="deseq2", source="openalex")
    assert "error" in result
    assert "OpenAlex search failed" in result["error"]


_PUBMED_ESUMMARY = {
    "result": {
        "uids": ["111", "222"],
        "111": {
            "title": "A methods paper",
            "authors": [{"name": "Love MI"}, {"name": "Huber W"}],
            "fulljournalname": "Genome Biology",
            "pubdate": "2014 Dec",
            "articleids": [{"idtype": "doi", "value": "10.1186/s13059-014-0550-8"}],
        },
        "222": {
            "title": "A second paper",
            "authors": [{"name": "Doe J"}],
            "source": "J Testing",
            "pubdate": "2023",
            "articleids": [],
        },
    }
}


@pytest.mark.asyncio
async def test_pubmed_search_happy_path(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "esearch" in request.url.path:
            return _json_response({"esearchresult": {"idlist": ["111", "222"]}})
        if "esummary" in request.url.path:
            return _json_response(_PUBMED_ESUMMARY)
        if "efetch" in request.url.path:
            return httpx.Response(200, text=_EFETCH_XML)
        raise AssertionError(f"unexpected path {request.url.path}")

    _install_transport(monkeypatch, handler)

    result = await research_tools._search_literature(ToolContext(), query="rna-seq", source="pubmed", max_results=2)

    assert result["count"] == 2
    first, second = result["results"]
    assert first["pmid"] == "111"
    assert first["title"] == "A methods paper"
    assert first["authors"] == ["Love MI", "Huber W"]
    assert first["journal"] == "Genome Biology"
    assert first["year"] == "2014"
    assert first["doi"] == "10.1186/s13059-014-0550-8"
    assert "BACKGROUND: Context matters." in first["abstract"]
    assert second["pmid"] == "222"
    assert second["doi"] == ""
    assert "paywalled" in second["access_note"]


@pytest.mark.asyncio
async def test_pubmed_search_empty_and_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_transport(monkeypatch, lambda request: _json_response({"esearchresult": {"idlist": []}}))
    result = await research_tools._search_literature(ToolContext(), query="nothing")
    assert result == {"source": "pubmed", "query": "nothing", "results": [], "count": 0}

    _install_transport(monkeypatch, lambda request: httpx.Response(429, text="slow down"))
    result = await research_tools._search_literature(ToolContext(), query="rna-seq")
    assert "error" in result
    assert "PubMed search failed" in result["error"]


_ARXIV_FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2401.12345v2</id>
    <title>  A   Very Recent Method </title>
    <summary> We propose a thing.
With details.</summary>
    <published>2024-01-22T00:00:00Z</published>
    <author><name>Ada Lovelace</name></author>
    <author><name>Grace Hopper</name></author>
    <link href="http://arxiv.org/abs/2401.12345v2" rel="alternate" type="text/html"/>
    <link title="pdf" href="http://arxiv.org/pdf/2401.12345v2" type="application/pdf"/>
  </entry>
</feed>
"""


@pytest.mark.asyncio
async def test_arxiv_search_happy_path(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "export.arxiv.org"
        return httpx.Response(200, text=_ARXIV_FEED)

    _install_transport(monkeypatch, handler)

    result = await research_tools._search_literature(ToolContext(), query="protein folding", source="arxiv",
                                                      max_results=3)

    assert result["count"] == 1
    paper = result["results"][0]
    assert paper["arxiv_id"] == "2401.12345v2"
    assert paper["title"] == "A Very Recent Method"  # whitespace collapsed
    assert paper["authors"] == ["Ada Lovelace", "Grace Hopper"]
    assert paper["published"].startswith("2024-01-22")
    assert "We propose a thing." in paper["summary"]
    assert paper["pdf_url"] == "http://arxiv.org/pdf/2401.12345v2"


@pytest.mark.asyncio
async def test_arxiv_search_empty_and_error(monkeypatch: pytest.MonkeyPatch) -> None:
    empty_feed = '<feed xmlns="http://www.w3.org/2005/Atom"></feed>'
    _install_transport(monkeypatch, lambda request: httpx.Response(200, text=empty_feed))
    result = await research_tools._search_literature(ToolContext(), query="nothing", source="arxiv")
    assert result == {"source": "arxiv", "query": "nothing", "results": [], "count": 0}

    _install_transport(monkeypatch, lambda request: httpx.Response(502, text="bad gateway"))
    result = await research_tools._search_literature(ToolContext(), query="protein", source="arxiv")
    assert "error" in result
    assert "arXiv search failed" in result["error"]


_EFETCH_XML = """<PubmedArticleSet>
  <PubmedArticle>
    <MedlineCitation>
      <PMID>111</PMID>
      <Article>
        <Abstract>
          <AbstractText Label="BACKGROUND">Context matters.</AbstractText>
          <AbstractText>We did a study.</AbstractText>
        </Abstract>
      </Article>
    </MedlineCitation>
  </PubmedArticle>
</PubmedArticleSet>
"""


@pytest.mark.asyncio
async def test_get_paper_routes_by_identifier(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.url.host}{request.url.path}")
        host = request.url.host
        if host == "api.openalex.org":
            return _json_response(_OPENALEX_WORK)
        if "esummary" in request.url.path:
            return _json_response(_PUBMED_ESUMMARY)
        if "efetch" in request.url.path:
            return httpx.Response(200, text=_EFETCH_XML)
        if host == "export.arxiv.org":
            return httpx.Response(200, text=_ARXIV_FEED)
        raise AssertionError(f"unexpected request {request.url}")

    _install_transport(monkeypatch, handler)

    doi_card = await research_tools._get_paper(ToolContext(), identifier="10.1186/s13059-014-0550-8")
    assert doi_card["identifier_type"] == "doi"
    assert doi_card["title"].startswith("Moderated estimation")
    assert doi_card["abstract"] == "Shrinkage of fold change."

    # DOI URL / doi: prefixes normalize to the bare DOI.
    prefixed = await research_tools._get_paper(ToolContext(), identifier="https://doi.org/10.1186/s13059-014-0550-8")
    assert prefixed["identifier_type"] == "doi"

    arxiv_card = await research_tools._get_paper(ToolContext(), identifier="arXiv:2401.12345")
    assert arxiv_card["identifier_type"] == "arxiv"
    assert arxiv_card["title"] == "A Very Recent Method"
    assert "We propose a thing." in arxiv_card["abstract"]

    pmid_card = await research_tools._get_paper(ToolContext(), identifier="111")
    assert pmid_card["identifier_type"] == "pmid"
    assert pmid_card["pmid"] == "111"
    assert "BACKGROUND: Context matters." in pmid_card["abstract"]

    assert any("api.openalex.org" in c for c in calls)
    assert any("export.arxiv.org" in c for c in calls)
    assert any("esummary" in c for c in calls)


@pytest.mark.asyncio
async def test_get_paper_unknown_identifier_and_api_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_transport(monkeypatch, lambda request: _json_response({}))

    result = await research_tools._get_paper(ToolContext(), identifier="not a paper id")
    assert "error" in result
    assert "DOI" in result["error"]

    _install_transport(monkeypatch, lambda request: httpx.Response(404, text="not found"))
    result = await research_tools._get_paper(ToolContext(), identifier="10.0000/missing")
    assert "error" in result
    assert "Paper lookup failed" in result["error"]


@pytest.mark.asyncio
async def test_citation_lookup_happy_path(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "cites" in url:
            return _json_response({"results": [_OPENALEX_WORK]})
        return _json_response(_OPENALEX_WORK)

    _install_transport(monkeypatch, handler)

    result = await research_tools._citation_lookup(ToolContext(), doi="10.1186/s13059-014-0550-8")

    assert result["doi"] == "10.1186/s13059-014-0550-8"
    assert result["cited_by_count"] == 42000
    assert result["references_count"] == 2
    assert len(result["top_citing_works"]) == 1
    assert result["top_citing_works"][0]["title"].startswith("Moderated estimation")
    assert "abstract" not in result["top_citing_works"][0]


@pytest.mark.asyncio
async def test_citation_lookup_rejects_non_doi_and_handles_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_transport(monkeypatch, lambda request: _json_response({}))

    result = await research_tools._citation_lookup(ToolContext(), doi="2401.12345")
    assert "error" in result
    assert "expects a DOI" in result["error"]

    _install_transport(monkeypatch, lambda request: httpx.Response(500, text="boom"))
    result = await research_tools._citation_lookup(ToolContext(), doi="10.1186/s13059-014-0550-8")
    assert "error" in result
    assert "Citation lookup failed" in result["error"]


@pytest.mark.asyncio
async def test_research_tools_registered_and_async_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    assert [tool.name for tool in research_tools.RESEARCH_TOOLS] == ["search_literature", "get_paper", "citation_lookup"]
    for name in ("literature_search", "pubmed_search", "arxiv_search", "europepmc_search", "clinicaltrials_search"):
        assert get_tool(name) is None, name

    _install_transport(monkeypatch, lambda request: _json_response({"results": []}))
    result = await aexecute_tool("search_literature", {"query": "deseq2", "source": "openalex"}, ToolContext())
    assert result["status"] == "ok"
    assert result["result"]["count"] == 0


@pytest.mark.asyncio
async def test_search_literature_rejects_unknown_source_and_bad_year(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_transport(monkeypatch, lambda request: (_ for _ in ()).throw(AssertionError("no request expected")))

    unknown = await aexecute_tool("search_literature", {"query": "x", "source": "scholar"}, ToolContext())
    assert unknown["status"] == "error"
    assert "pubmed, openalex, europepmc, arxiv, clinicaltrials" in unknown["error"]

    bad_year = await aexecute_tool("search_literature", {"query": "x", "year_from": "recent"}, ToolContext())
    assert bad_year["status"] == "error"
    assert "year_from" in bad_year["error"]


@pytest.mark.asyncio
async def test_search_literature_year_from_reaches_each_index(monkeypatch: pytest.MonkeyPatch) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.host == "export.arxiv.org":
            return httpx.Response(200, text=_ARXIV_FEED)
        if request.url.host == "clinicaltrials.gov":
            return _json_response(_CLINICALTRIALS_RESULT)
        return _json_response({"esearchresult": {"idlist": []}, "resultList": {"result": []}})

    _install_transport(monkeypatch, handler)

    await research_tools._search_literature(ToolContext(), query="rna", source="pubmed", year_from=2021)
    assert requests[-1].url.params["mindate"] == "2021"
    assert requests[-1].url.params["datetype"] == "pdat"

    await research_tools._search_literature(ToolContext(), query="rna", source="europepmc", year_from=2021)
    assert requests[-1].url.params["query"] == "(rna) AND PUB_YEAR:[2021 TO 3000]"

    # arXiv has no date filter in its query API: older preprints are dropped here.
    newer = await research_tools._search_literature(ToolContext(), query="rna", source="arxiv", year_from=2024)
    older = await research_tools._search_literature(ToolContext(), query="rna", source="arxiv", year_from=2025)
    assert newer["count"] == 1 and older["count"] == 0

    trials = await research_tools._search_literature(ToolContext(), query="glioma", source="clinicaltrials",
                                                     year_from=2021)
    assert trials["count"] == 2
    assert "not applied" in trials["note"]


def test_importing_the_research_tools_does_not_import_httpx() -> None:
    """httpx pulls in its command-line extras at import; the server should not pay that at start-up."""
    repo = Path(__file__).resolve().parents[2]
    completed = subprocess.run(
        [sys.executable, "-c", "import sys, bionodulo.ai.research_tools; print('httpx' in sys.modules)"],
        cwd=repo, capture_output=True, text=True, timeout=120,
        env={**os.environ, "PYTHONPATH": os.pathsep.join([str(repo), os.environ.get("PYTHONPATH", "")])},
    )
    assert completed.returncode == 0, completed.stderr[-2000:]
    assert completed.stdout.strip().splitlines()[-1] == "False"


_EUROPEPMC_RESULT = {
    "resultList": {
        "result": [
            {
                "id": "PPR123456",
                "source": "PPR",
                "doi": "10.1101/2024.01.01.123456",
                "title": "A bioRxiv preprint on RNA velocity",
                "authorString": "Doe J, Smith A",
                "journalTitle": "bioRxiv",
                "pubYear": "2024",
                "abstractText": "Preprint abstract.",
                "isOpenAccess": "Y",
            },
            {
                "id": "38888888",
                "source": "MED",
                "pmid": "38888888",
                "title": "A PubMed journal article",
                "authorString": "Lee K",
                "journalTitle": "Nature Methods",
                "pubYear": "2024",
                "isOpenAccess": "N",
            },
        ]
    }
}


@pytest.mark.asyncio
async def test_europepmc_search_happy_path(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "www.ebi.ac.uk"
        assert "rna+velocity" in str(request.url) or "rna velocity" in str(request.url) or "rna" in str(request.url)
        return _json_response(_EUROPEPMC_RESULT)

    _install_transport(monkeypatch, handler)

    result = await research_tools._search_literature(ToolContext(), query="rna velocity", source="europepmc",
                                                      max_results=5)

    assert result["count"] == 2
    preprint, article = result["results"]
    assert preprint["source"] == "PPR"  # bioRxiv/medRxiv preprint marker
    assert preprint["doi"] == "10.1101/2024.01.01.123456"
    assert preprint["authors"] == ["Doe J", "Smith A"]
    assert preprint["is_open_access"] is True
    assert preprint["url"] == "https://europepmc.org/article/PPR/PPR123456"
    assert article["source"] == "MED"
    assert article["pmid"] == "38888888"
    assert article["abstract"] == ""


@pytest.mark.asyncio
async def test_europepmc_search_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_transport(monkeypatch, lambda request: httpx.Response(503, text="down"))
    result = await research_tools._search_literature(ToolContext(), query="deseq2", source="europepmc")
    assert "error" in result
    assert "Europe PMC search failed" in result["error"]


_CLINICALTRIALS_RESULT = {
    "studies": [
        {
            "protocolSection": {
                "identificationModule": {"nctId": "NCT01234567", "briefTitle": "Drug X in Glioma"},
                "statusModule": {"overallStatus": "RECRUITING"},
                "designModule": {"phases": ["PHASE2"]},
                "sponsorCollaboratorsModule": {"leadSponsor": {"name": "Acme Oncology"}},
            }
        },
        {
            "protocolSection": {
                "identificationModule": {"nctId": "NCT07654321", "officialTitle": "Drug Y Basket Study"},
                "statusModule": {"overallStatus": "COMPLETED"},
                "designModule": {},
                "sponsorCollaboratorsModule": {"leadSponsor": {"name": "State University"}},
            }
        },
    ]
}


@pytest.mark.asyncio
async def test_clinicaltrials_search_happy_path(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "clinicaltrials.gov"
        assert request.url.path == "/api/v2/studies"
        return _json_response(_CLINICALTRIALS_RESULT)

    _install_transport(monkeypatch, handler)

    result = await research_tools._search_literature(ToolContext(), query="glioma", source="clinicaltrials",
                                                      max_results=5)

    assert result["count"] == 2
    first, second = result["results"]
    assert first["nct_id"] == "NCT01234567"
    assert first["title"] == "Drug X in Glioma"
    assert first["status"] == "RECRUITING"
    assert first["phase"] == "PHASE2"
    assert first["sponsor"] == "Acme Oncology"
    assert first["url"] == "https://clinicaltrials.gov/study/NCT01234567"
    assert second["title"] == "Drug Y Basket Study"  # falls back to officialTitle
    assert second["phase"] == ""


@pytest.mark.asyncio
async def test_clinicaltrials_search_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_transport(monkeypatch, lambda request: httpx.Response(500, text="boom"))
    result = await research_tools._search_literature(ToolContext(), query="glioma", source="clinicaltrials")
    assert "error" in result
    assert "ClinicalTrials.gov search failed" in result["error"]


@pytest.mark.asyncio
async def test_concurrent_searches_of_one_source_go_out_one_interval_apart(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    waits: list[float] = []

    async def recorded_sleep(seconds: float) -> None:
        waits.append(seconds)
        await asyncio.sleep(0)  # let the other searches run meanwhile, as a real wait would

    monkeypatch.setattr(research_tools, "_SLEEP", recorded_sleep)
    monkeypatch.setattr(research_tools, "_last_request_at", {})
    interval = research_tools._HOST_MIN_INTERVAL_S["export.arxiv.org"]

    await asyncio.gather(*(research_tools._throttle("https://export.arxiv.org/api/query?q=x") for _ in range(3)))
    await research_tools._throttle("https://api.openalex.org/works")

    # The first goes at once, the next two one and two intervals later; another
    # source has its own pace.
    assert len(waits) == 2
    assert interval - 0.5 < waits[0] <= interval
    assert 2 * interval - 0.5 < waits[1] <= 2 * interval
