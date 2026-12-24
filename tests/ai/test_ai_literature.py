"""The literature tool returns abstracts and flags paywalled papers.

Research mode grounds new workflow designs in current best practices, which
takes more than a title list: the assistant needs abstracts to extract the
consensus, and needs to know which papers it could NOT read so it can ask the
user for them instead of guessing. ``search_literature`` searches PubMed by
default; its other sources are covered in ``tests/ai/test_research_tools.py``.
"""

from __future__ import annotations

import json

import httpx
import pytest

from bionodulo.ai import research_tools
from bionodulo.ai.tools import ToolContext, aexecute_tool

_SUMMARY = {
    "result": {
        "111": {
            "title": "Moderated estimation of fold change",
            "authors": [{"name": "Love MI"}],
            "fulljournalname": "Genome Biology",
            "pubdate": "2014 Dec",
            "articleids": [
                {"idtype": "doi", "value": "10.1186/s13059-014-0550-8"},
                {"idtype": "pmc", "value": "PMC4302049"},
            ],
        },
        "222": {
            "title": "A paywalled methods paper",
            "authors": [{"name": "Doe J"}],
            "fulljournalname": "Closed Access Weekly",
            "pubdate": "2023",
            "articleids": [{"idtype": "doi", "value": "10.0000/closed.1"}],
        },
    }
}

_FETCH_XML = """<PubmedArticleSet>
  <PubmedArticle>
    <MedlineCitation>
      <PMID>111</PMID>
      <Article>
        <Abstract>
          <AbstractText Label="BACKGROUND">Differential analysis needs shrinkage.</AbstractText>
          <AbstractText>We present a method.</AbstractText>
        </Abstract>
      </Article>
    </MedlineCitation>
  </PubmedArticle>
</PubmedArticleSet>
"""


def _install(monkeypatch: pytest.MonkeyPatch, handler) -> None:
    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(research_tools, "_TRANSPORT", httpx.MockTransport(handler))
    monkeypatch.setattr(research_tools, "_SLEEP", no_sleep)
    monkeypatch.setattr(research_tools, "_last_request_at", {})


def _pubmed(request: httpx.Request) -> httpx.Response:
    if "esearch" in request.url.path:
        return httpx.Response(200, json={"esearchresult": {"idlist": ["111", "222"]}})
    if "esummary" in request.url.path:
        return httpx.Response(200, content=json.dumps(_SUMMARY))
    if "efetch" in request.url.path:
        return httpx.Response(200, text=_FETCH_XML)
    raise AssertionError(f"unexpected URL {request.url}")


@pytest.mark.asyncio
async def test_search_literature_returns_abstracts_and_open_access_links(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, _pubmed)

    result = await aexecute_tool("search_literature", {"query": "rna-seq", "max_results": 2}, ToolContext())

    assert result["status"] == "ok", result
    found = result["result"]
    assert found["source"] == "pubmed"
    assert found["count"] == 2
    open_paper, closed_paper = found["results"]

    assert open_paper["pmid"] == "111"
    assert "BACKGROUND: Differential analysis needs shrinkage." in open_paper["abstract"]
    assert "We present a method." in open_paper["abstract"]
    assert open_paper["free_full_text_url"] == "https://pmc.ncbi.nlm.nih.gov/articles/PMC4302049/"
    assert open_paper["doi_url"] == "https://doi.org/10.1186/s13059-014-0550-8"
    assert "access_note" not in open_paper

    # Paywalled: no abstract, no PMC full text — the assistant must be told to
    # ask the user for the paper rather than guess at its methods.
    assert closed_paper["pmid"] == "222"
    assert closed_paper["abstract"] == ""
    assert "free_full_text_url" not in closed_paper
    assert "paywalled" in closed_paper["access_note"]


@pytest.mark.asyncio
async def test_search_literature_handles_empty_result_sets(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, lambda request: httpx.Response(200, json={"esearchresult": {"idlist": []}}))

    result = await aexecute_tool("search_literature", {"query": "nothing matches this"}, ToolContext())

    assert result["result"] == {"source": "pubmed", "query": "nothing matches this", "results": [], "count": 0}
