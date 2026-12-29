"""Literature/research tools for the BioNodulo AI assistant.

Free, keyless scholarly APIs — no credentials required anywhere:

- OpenAlex (https://api.openalex.org): broad citation-index search, single-work
  lookup by DOI, and citation graphs (citing works, references).
- NCBI E-utilities (PubMed): biomedical literature search and metadata.
- arXiv (export.arxiv.org/api/query): preprint search and lookup.
- Europe PMC (www.ebi.ac.uk/europepmc): biomedical literature including
  bioRxiv/medRxiv preprints (per-result ``source`` field).
- ClinicalTrials.gov v2: clinical study search (NCT id, status, phase, sponsor).

The assistant sees one ``search_literature`` tool whose ``source`` argument
picks the index, plus ``get_paper`` and ``citation_lookup``. All handlers are
async, share one ``httpx.AsyncClient`` per call with a 30 s timeout, throttle
per host (a simple minimum-interval delay in the spirit of the nim_family
token bucket), and return structured ``{"error": ...}`` dicts instead of
raising on API failures. Parsing is stdlib-only: JSON plus ``xml.etree`` for
the arXiv Atom feed and PubMed abstracts. httpx is imported on first use: its
package import pulls in its command-line extras, which the server never needs
at start-up.

``_TRANSPORT`` and ``_SLEEP`` are module-level seams for tests: a
``httpx.MockTransport`` swaps out the network, and a no-op sleep removes the
throttle delay.
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
import time
import xml.etree.ElementTree as ET
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urlsplit

from bionodulo.ai.tool_types import ToolDefinition, ToolParameter

if TYPE_CHECKING:
    import httpx

    from bionodulo.ai.tools import ToolContext

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT_S = 30.0
USER_AGENT = "BioNodulo/2.0 (AI assistant research tools; mailto:bionodulo@users.noreply.github.com)"

OPENALEX_BASE = "https://api.openalex.org"
NCBI_BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
ARXIV_BASE = "https://export.arxiv.org/api/query"
EUROPEPMC_BASE = "https://www.ebi.ac.uk/europepmc/webservices/rest"
CLINICALTRIALS_BASE = "https://clinicaltrials.gov/api/v2"

#: Minimum seconds between requests to the same host. OpenAlex's polite pool
#: allows ~10 req/s, NCBI 3 req/s without a key, and arXiv asks for ~3 s.
_HOST_MIN_INTERVAL_S = {
    "api.openalex.org": 0.1,
    "eutils.ncbi.nlm.nih.gov": 0.34,
    "export.arxiv.org": 3.0,
    "www.ebi.ac.uk": 0.34,
    "clinicaltrials.gov": 0.34,
}
_DEFAULT_MIN_INTERVAL_S = 0.5

# Test seams: a MockTransport replaces the network; a no-op replaces the sleep.
_TRANSPORT: httpx.AsyncBaseTransport | None = None
_SLEEP = asyncio.sleep

#: When the latest request to each host was sent or is due to be sent.
_last_request_at: dict[str, float] = {}
_last_request_lock = threading.Lock()


async def _throttle(url: str) -> None:
    """Enforce the per-host minimum interval before a request.

    Each caller books its own send time under a lock before it waits, so
    searches running at the same time line up one interval apart instead of
    all reading the same last time and going out together. The lock is never
    held across the wait.
    """
    host = urlsplit(url).hostname or ""
    interval = _HOST_MIN_INTERVAL_S.get(host, _DEFAULT_MIN_INTERVAL_S)
    with _last_request_lock:
        now = time.monotonic()
        last = _last_request_at.get(host)
        send_at = now if last is None else max(now, last + interval)
        _last_request_at[host] = send_at
    if send_at > now:
        await _SLEEP(send_at - now)


def _new_client() -> httpx.AsyncClient:
    import httpx

    return httpx.AsyncClient(
        timeout=REQUEST_TIMEOUT_S,
        transport=_TRANSPORT,
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
    )


async def _get_json(client: httpx.AsyncClient, url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """GET JSON with throttling; raises httpx.HTTPError on failure."""
    await _throttle(url)
    response = await client.get(url, params=params)
    response.raise_for_status()
    return response.json()


async def _get_text(client: httpx.AsyncClient, url: str, params: dict[str, Any] | None = None) -> str:
    await _throttle(url)
    response = await client.get(url, params=params)
    response.raise_for_status()
    return response.text


def _clamp_count(value: Any, default: int, maximum: int) -> int:
    try:
        count = int(value) if value is not None else default
    except (TypeError, ValueError):
        count = default
    return max(1, min(count, maximum))


def _year(value: Any) -> int | None:
    """``year_from`` as an int; ``None`` when absent. Raises ValueError when malformed."""
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"year_from must be an integer year, got {value!r}") from None


# ---------------------------------------------------------------------------
# OpenAlex
# ---------------------------------------------------------------------------


def _openalex_abstract(work: dict[str, Any]) -> str:
    """Rebuild plain-text abstract from OpenAlex's abstract_inverted_index."""
    index = work.get("abstract_inverted_index")
    if not isinstance(index, dict) or not index:
        return ""
    positions: dict[int, str] = {}
    for word, offsets in index.items():
        for offset in offsets or []:
            try:
                positions[int(offset)] = str(word)
            except (TypeError, ValueError):
                continue
    return " ".join(positions[i] for i in sorted(positions))


def _openalex_card(work: dict[str, Any], *, abstract: bool = True) -> dict[str, Any]:
    authors = [
        str((a.get("author") or {}).get("display_name") or "")
        for a in (work.get("authorships") or [])[:3]
        if isinstance(a, dict)
    ]
    authors = [a for a in authors if a]
    location = work.get("primary_location") or {}
    source = location.get("source") or {}
    open_access = work.get("open_access") or {}
    doi = str(work.get("doi") or "")
    if doi.startswith("https://doi.org/"):
        doi = doi[len("https://doi.org/"):]
    card: dict[str, Any] = {
        "openalex_id": work.get("id", ""),
        "title": work.get("title") or work.get("display_name") or "",
        "authors": authors,
        "year": work.get("publication_year"),
        "venue": source.get("display_name") or "",
        "doi": doi,
        "doi_url": f"https://doi.org/{doi}" if doi else "",
        "citation_count": work.get("cited_by_count", 0),
        "open_access_pdf": open_access.get("oa_url") or "",
    }
    if abstract:
        card["abstract"] = _openalex_abstract(work)
    return card


async def _openalex_search(query: str, count: int, year_from: int | None) -> dict[str, Any]:
    """Search OpenAlex for works matching a free-text query."""
    params: dict[str, Any] = {"search": query, "per-page": count}
    if year_from is not None:
        params["filter"] = f"from_publication_date:{year_from}-01-01"
    try:
        async with _new_client() as client:
            payload = await _get_json(client, f"{OPENALEX_BASE}/works", params=params)
    except Exception as exc:
        return {"error": f"OpenAlex search failed: {exc}", "query": query}
    works = payload.get("results") or []
    results = [_openalex_card(w) for w in works if isinstance(w, dict)]
    return {"query": query, "results": results, "count": len(results)}


# ---------------------------------------------------------------------------
# PubMed (NCBI E-utilities)
# ---------------------------------------------------------------------------


def _pubmed_entry_card(pmid: str, entry: dict[str, Any]) -> dict[str, Any]:
    doi = ""
    pmc = ""
    for article_id in entry.get("articleids", []) or []:
        idtype = article_id.get("idtype")
        if idtype == "doi" and not doi:
            doi = article_id.get("value", "")
        elif idtype == "pmc" and not pmc:
            pmc = article_id.get("value", "")
    card: dict[str, Any] = {
        "pmid": pmid,
        "title": entry.get("title", ""),
        "authors": [a.get("name", "") for a in (entry.get("authors") or [])][:6],
        "journal": entry.get("fulljournalname") or entry.get("source", ""),
        "year": (entry.get("pubdate", "") or "")[:4],
        "doi": doi,
        "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
        "doi_url": f"https://doi.org/{doi}" if doi else "",
    }
    if pmc:
        # A PubMed Central id means a free full text exists.
        card["free_full_text_url"] = f"https://pmc.ncbi.nlm.nih.gov/articles/{pmc}/"
    return card


def _pubmed_abstracts_from_xml(xml_text: str) -> dict[str, str]:
    """PMID -> abstract text parsed from an efetch PubmedArticleSet."""
    abstracts: dict[str, str] = {}
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return abstracts
    for article in root.iter("PubmedArticle"):
        pmid_el = article.find("./MedlineCitation/PMID")
        pmid = pmid_el.text if pmid_el is not None else None
        if not pmid or not pmid.strip():
            continue
        parts = []
        for abstext in article.findall("./MedlineCitation/Article/Abstract/AbstractText"):
            text = "".join(abstext.itertext()).strip()
            if not text:
                continue
            label = abstext.get("Label")
            parts.append(f"{label}: {text}" if label else text)
        abstract = "\n".join(parts).strip()
        if abstract:
            abstracts[pmid.strip()] = abstract[:4000]
    return abstracts


async def _pubmed_search(query: str, count: int, year_from: int | None) -> dict[str, Any]:
    """Search PubMed (esearch + esummary) and read the abstracts (efetch).

    A paper with neither an abstract nor a PubMed Central copy carries an
    ``access_note``, so the assistant asks the user for it instead of
    guessing at its methods.
    """
    term: dict[str, Any] = {"db": "pubmed", "term": query, "retmax": count, "retmode": "json"}
    if year_from is not None:
        term.update({"datetype": "pdat", "mindate": str(year_from), "maxdate": "3000"})
    try:
        async with _new_client() as client:
            search = await _get_json(client, f"{NCBI_BASE}/esearch.fcgi", params=term)
            ids = (search.get("esearchresult", {}) or {}).get("idlist", []) or []
            if not ids:
                return {"query": query, "results": [], "count": 0}
            summary = await _get_json(
                client,
                f"{NCBI_BASE}/esummary.fcgi",
                params={"db": "pubmed", "id": ",".join(ids), "retmode": "json"},
            )
            abstracts = _pubmed_abstracts_from_xml(await _get_text(
                client,
                f"{NCBI_BASE}/efetch.fcgi",
                params={"db": "pubmed", "id": ",".join(ids), "rettype": "abstract", "retmode": "xml"},
            ))
    except Exception as exc:
        return {"error": f"PubMed search failed: {exc}", "query": query}
    payload = summary.get("result", {}) or {}
    results = []
    for pmid in ids:
        card = _pubmed_entry_card(pmid, payload.get(pmid) or {})
        card["abstract"] = abstracts.get(pmid, "")
        if not card["abstract"] and "free_full_text_url" not in card:
            card["access_note"] = (
                "No abstract or free full text available — the paper is likely "
                "paywalled. Ask the user to upload the PDF or paste the relevant "
                "sections before relying on it."
            )
        results.append(card)
    return {"query": query, "results": results, "count": len(results)}


# ---------------------------------------------------------------------------
# arXiv
# ---------------------------------------------------------------------------

_ARXIV_NS = {"atom": "http://www.w3.org/2005/Atom"}


def _arxiv_cards_from_xml(xml_text: str) -> list[dict[str, Any]]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    cards: list[dict[str, Any]] = []
    for entry in root.findall("atom:entry", _ARXIV_NS):
        raw_id = (entry.findtext("atom:id", default="", namespaces=_ARXIV_NS) or "").strip()
        arxiv_id = raw_id.rsplit("/abs/", 1)[-1]
        title = " ".join((entry.findtext("atom:title", default="", namespaces=_ARXIV_NS) or "").split())
        summary = " ".join((entry.findtext("atom:summary", default="", namespaces=_ARXIV_NS) or "").split())
        published = (entry.findtext("atom:published", default="", namespaces=_ARXIV_NS) or "").strip()
        authors = [
            (a.findtext("atom:name", default="", namespaces=_ARXIV_NS) or "").strip()
            for a in entry.findall("atom:author", _ARXIV_NS)
        ]
        pdf_url = ""
        for link in entry.findall("atom:link", _ARXIV_NS):
            if link.get("title") == "pdf" or link.get("type") == "application/pdf":
                pdf_url = link.get("href", "")
                break
        cards.append(
            {
                "arxiv_id": arxiv_id,
                "title": title,
                "authors": [a for a in authors if a],
                "published": published,
                "summary": summary[:4000],
                "pdf_url": pdf_url,
                "url": raw_id,
            }
        )
    return cards


async def _arxiv_search(query: str, count: int, year_from: int | None) -> dict[str, Any]:
    """Search the arXiv API (Atom feed parsed with stdlib xml.etree)."""
    try:
        async with _new_client() as client:
            text = await _get_text(
                client,
                ARXIV_BASE,
                params={
                    "search_query": f"all:{query}",
                    "start": 0,
                    "max_results": count,
                    "sortBy": "relevance",
                },
            )
    except Exception as exc:
        return {"error": f"arXiv search failed: {exc}", "query": query}
    results = _arxiv_cards_from_xml(text)
    if year_from is not None:
        results = [card for card in results
                   if card["published"][:4].isdigit() and int(card["published"][:4]) >= year_from]
    return {"query": query, "results": results, "count": len(results)}


# ---------------------------------------------------------------------------
# Europe PMC (covers PubMed + bioRxiv/medRxiv preprints)
# ---------------------------------------------------------------------------


def _europepmc_card(entry: dict[str, Any]) -> dict[str, Any]:
    source = str(entry.get("source") or "")
    entry_id = str(entry.get("id") or "")
    return {
        "id": entry_id,
        "source": source,  # MED = PubMed, PMC, PPR = preprint (bioRxiv/medRxiv), ...
        "pmid": entry.get("pmid") or "",
        "doi": entry.get("doi") or "",
        "title": entry.get("title") or "",
        "authors": str(entry.get("authorString") or "").split(", ")[:6] if entry.get("authorString") else [],
        "journal": entry.get("journalTitle") or "",
        "year": entry.get("pubYear") or "",
        "abstract": (entry.get("abstractText") or "")[:4000],
        "is_open_access": entry.get("isOpenAccess") == "Y",
        "url": f"https://europepmc.org/article/{source}/{entry_id}" if source and entry_id else "",
    }


async def _europepmc_search(query: str, count: int, year_from: int | None) -> dict[str, Any]:
    """Search Europe PMC (keyless), which also indexes bioRxiv/medRxiv preprints."""
    search = f"({query}) AND PUB_YEAR:[{year_from} TO 3000]" if year_from is not None else query
    try:
        async with _new_client() as client:
            payload = await _get_json(
                client,
                f"{EUROPEPMC_BASE}/search",
                params={"query": search, "format": "json", "pageSize": count},
            )
    except Exception as exc:
        return {"error": f"Europe PMC search failed: {exc}", "query": query}
    entries = (payload.get("resultList") or {}).get("result") or []
    results = [_europepmc_card(e) for e in entries if isinstance(e, dict)]
    return {"query": query, "results": results, "count": len(results)}


# ---------------------------------------------------------------------------
# ClinicalTrials.gov (API v2)
# ---------------------------------------------------------------------------


def _clinicaltrials_card(study: dict[str, Any]) -> dict[str, Any]:
    protocol = study.get("protocolSection") or {}
    identification = protocol.get("identificationModule") or {}
    status = protocol.get("statusModule") or {}
    design = protocol.get("designModule") or {}
    sponsor = protocol.get("sponsorCollaboratorsModule") or {}
    nct_id = identification.get("nctId") or ""
    phases = design.get("phases") or []
    return {
        "nct_id": nct_id,
        "title": identification.get("briefTitle") or identification.get("officialTitle") or "",
        "status": status.get("overallStatus") or "",
        "phase": ", ".join(str(p) for p in phases),
        "sponsor": (sponsor.get("leadSponsor") or {}).get("name") or "",
        "url": f"https://clinicaltrials.gov/study/{nct_id}" if nct_id else "",
    }


async def _clinicaltrials_search(query: str, count: int, year_from: int | None) -> dict[str, Any]:
    """Search ClinicalTrials.gov (API v2, keyless) for clinical studies."""
    try:
        async with _new_client() as client:
            payload = await _get_json(
                client,
                f"{CLINICALTRIALS_BASE}/studies",
                params={"query.term": query, "pageSize": count},
            )
    except Exception as exc:
        return {"error": f"ClinicalTrials.gov search failed: {exc}", "query": query}
    studies = payload.get("studies") or []
    results = [_clinicaltrials_card(s) for s in studies if isinstance(s, dict)]
    found: dict[str, Any] = {"query": query, "results": results, "count": len(results)}
    if year_from is not None:
        found["note"] = "year_from is not applied to ClinicalTrials.gov results."
    return found


_SEARCH_SOURCES = {
    "pubmed": _pubmed_search,
    "openalex": _openalex_search,
    "europepmc": _europepmc_search,
    "arxiv": _arxiv_search,
    "clinicaltrials": _clinicaltrials_search,
}


async def _search_literature(
    ctx: ToolContext,
    query: str,
    source: str | None = "pubmed",
    max_results: int | None = 5,
    year_from: int | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Search one scholarly index; ``source`` picks which."""
    name = str(source or "pubmed").strip().lower()
    search = _SEARCH_SOURCES.get(name)
    if search is None:
        return {"error": f"Unknown source {source!r}; use one of: {', '.join(_SEARCH_SOURCES)}.",
                "query": query}
    try:
        since = _year(year_from)
    except ValueError as exc:
        return {"error": str(exc), "query": query}
    result = await search(query, _clamp_count(max_results, 5, 20), since)
    return {"source": name, **({"year_from": since} if since is not None else {}), **result}


# ---------------------------------------------------------------------------
# Identifier routing: get_paper / citation_lookup
# ---------------------------------------------------------------------------

_DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$", re.IGNORECASE)
_ARXIV_ID_RE = re.compile(r"^(\d{4}\.\d{4,5}|[a-z-]+(\.[A-Z]{2})?/\d{7})(v\d+)?$", re.IGNORECASE)
_PMID_RE = re.compile(r"^\d{1,9}$")


def _classify_identifier(identifier: str) -> tuple[str, str]:
    """Return (kind, normalized) for a DOI, arXiv id, or PMID."""
    value = str(identifier or "").strip()
    lowered = value.lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if lowered.startswith(prefix):
            return "doi", value[len(prefix):].strip()
    if lowered.startswith("arxiv:"):
        return "arxiv", value.split(":", 1)[1].strip()
    if _DOI_RE.match(value):
        return "doi", value
    if _ARXIV_ID_RE.match(value):
        return "arxiv", value
    if _PMID_RE.match(value):
        return "pmid", value
    return "unknown", value


async def _paper_by_doi(client: httpx.AsyncClient, doi: str) -> dict[str, Any]:
    encoded = quote(f"https://doi.org/{doi}", safe="")
    work = await _get_json(client, f"{OPENALEX_BASE}/works/{encoded}")
    card = _openalex_card(work)
    card["identifier_type"] = "doi"
    return card


async def _paper_by_arxiv(client: httpx.AsyncClient, arxiv_id: str) -> dict[str, Any]:
    text = await _get_text(client, ARXIV_BASE, params={"id_list": arxiv_id, "max_results": 1})
    cards = _arxiv_cards_from_xml(text)
    if not cards:
        return {"error": f"No arXiv paper found for id '{arxiv_id}'."}
    card = cards[0]
    card["abstract"] = card.pop("summary")
    card["identifier_type"] = "arxiv"
    return card


async def _paper_by_pmid(client: httpx.AsyncClient, pmid: str) -> dict[str, Any]:
    summary = await _get_json(
        client,
        f"{NCBI_BASE}/esummary.fcgi",
        params={"db": "pubmed", "id": pmid, "retmode": "json"},
    )
    entry = (summary.get("result", {}) or {}).get(pmid)
    if not isinstance(entry, dict) or not entry.get("title"):
        return {"error": f"No PubMed record found for PMID '{pmid}'."}
    card = _pubmed_entry_card(pmid, entry)
    xml_text = await _get_text(
        client,
        f"{NCBI_BASE}/efetch.fcgi",
        params={"db": "pubmed", "id": pmid, "rettype": "abstract", "retmode": "xml"},
    )
    card["abstract"] = _pubmed_abstracts_from_xml(xml_text).get(pmid, "")
    card["identifier_type"] = "pmid"
    return card


async def _get_paper(ctx: ToolContext, identifier: str, **kwargs: Any) -> dict[str, Any]:
    """Resolve a DOI, arXiv id, or PMID to a metadata card plus abstract."""
    kind, value = _classify_identifier(identifier)
    if kind == "unknown":
        return {
            "error": (
                f"Could not interpret '{identifier}' as a DOI, arXiv id, or PMID. "
                "DOIs look like 10.xxxx/..., arXiv ids like 2401.12345, PMIDs are numeric."
            ),
            "identifier": identifier,
        }
    try:
        async with _new_client() as client:
            if kind == "doi":
                card = await _paper_by_doi(client, value)
            elif kind == "arxiv":
                card = await _paper_by_arxiv(client, value)
            else:
                card = await _paper_by_pmid(client, value)
    except Exception as exc:
        return {"error": f"Paper lookup failed for '{identifier}': {exc}", "identifier": identifier}
    card["identifier"] = identifier
    return card


async def open_access_excerpt_by_doi(doi: str) -> dict[str, Any] | None:
    """Read bounded methods/results text from Europe PMC's OA XML, when present.

    A metadata or abstract record is not the paper's methods. Keep the source
    URL and truncation explicit so a workflow draft cannot imply full review.
    """
    kind, value = _classify_identifier(doi)
    if kind != "doi":
        return None
    async with _new_client() as client:
        search = await _get_json(client, f"{EUROPEPMC_BASE}/search", {
            "query": f"DOI:{value}", "format": "json", "pageSize": 3,
        })
        entries = (search.get("resultList") or {}).get("result") or []
        match = next((entry for entry in entries if isinstance(entry, dict)
                      and str(entry.get("doi", "")).lower() == value.lower()
                      and entry.get("isOpenAccess") == "Y"
                      and re.fullmatch(r"PMC\d+", str(entry.get("pmcid", "")))), None)
        if match is None:
            return None
        pmcid = str(match["pmcid"])
        url = f"{EUROPEPMC_BASE}/{pmcid}/fullTextXML"
        await _throttle(url)
        xml_bytes = bytearray()
        async with client.stream("GET", url) as response:
            response.raise_for_status()
            async for chunk in response.aiter_bytes():
                xml_bytes.extend(chunk)
                if len(xml_bytes) > 2_000_000:
                    raise ValueError("Open-access article exceeds the 2 MB reading limit")
    root = ET.fromstring(bytes(xml_bytes))
    sections: list[tuple[int, str]] = []
    for section in root.findall("./body/sec"):
        title = " ".join((section.findtext("title") or "").split())
        if not re.search(r"method|material|result|data|analysis|implementation", title, re.I):
            continue
        content = " ".join(" ".join(section.itertext()).split())
        if content:
            priority = 0 if re.search(r"method|material|implementation", title, re.I) else 1
            sections.append((priority, content))
    if not sections:
        body = root.find("./body")
        if body is not None:
            sections = [(0, " ".join(" ".join(body.itertext()).split()))]
    if not sections:
        return None
    sections.sort(key=lambda item: item[0])
    selected: list[str] = []
    remaining = 24_000
    truncated = False
    for priority, content in sections:
        take = min(remaining, 16_000 if priority == 0 else 8_000)
        if take:
            selected.append(content[:take])
            remaining -= take
        truncated = truncated or len(content) > take
    full = "\n\n".join(selected)
    return {
        "title": match.get("title") or "",
        "doi": value,
        "source_url": f"https://europepmc.org/articles/{pmcid}",
        "xml_url": url,
        "full_text_excerpt": full,
        "full_text_truncated": truncated,
    }


async def _citation_lookup(ctx: ToolContext, doi: str, **kwargs: Any) -> dict[str, Any]:
    """OpenAlex citation profile for a DOI: counts and top citing works.

    Complements the workflow CITATION_DOIS export: DOIs collected from a run's
    tool citations can be enriched with live citation counts here.
    """
    kind, value = _classify_identifier(doi)
    if kind != "doi":
        return {"error": f"citation_lookup expects a DOI, got '{doi}'.", "doi": doi}
    encoded = quote(f"https://doi.org/{value}", safe="")
    try:
        async with _new_client() as client:
            work = await _get_json(client, f"{OPENALEX_BASE}/works/{encoded}")
            citing: list[dict[str, Any]] = []
            cited_by_url = work.get("cited_by_api_url") or ""
            if cited_by_url and work.get("cited_by_count"):
                # httpx replaces a URL's existing query string when ``params``
                # is given, so merge into the URL first (the cites: filter
                # embedded in cited_by_api_url must survive).
                import httpx

                citing_url = str(
                    httpx.URL(cited_by_url).copy_merge_params({"per-page": 5, "sort": "cited_by_count:desc"})
                )
                payload = await _get_json(client, citing_url)
                citing = [
                    _openalex_card(w, abstract=False)
                    for w in (payload.get("results") or [])[:5]
                    if isinstance(w, dict)
                ]
    except Exception as exc:
        return {"error": f"Citation lookup failed for DOI '{value}': {exc}", "doi": value}
    references = work.get("referenced_works") or []
    return {
        "doi": value,
        "title": work.get("title") or work.get("display_name") or "",
        "cited_by_count": work.get("cited_by_count", 0),
        "references_count": len(references),
        "top_citing_works": citing,
    }


RESEARCH_TOOLS: list[ToolDefinition] = [
    ToolDefinition(
        "search_literature",
        "Research the current literature (free, keyless). source picks the index: pubmed (default; biomedical, "
        "with abstracts and free full-text links), openalex (all fields, citation counts, open-access PDFs), "
        "europepmc (PubMed plus bioRxiv/medRxiv preprints; a result source of PPR marks a preprint), arxiv "
        "(newest preprints) or clinicaltrials (NCT id, status, phase, sponsor). ALWAYS use this before designing "
        "a new workflow from scratch, before choosing tools/nodes for an analysis, and whenever the user "
        "brainstorms an approach or asks about best practices. If a key paper carries an access_note (no "
        "abstract and no free full text), ask the user to upload it (give the link) before relying on it.",
        [
            ToolParameter("query", "string", "Search query"),
            ToolParameter("source", "string", "pubmed, openalex, europepmc, arxiv or clinicaltrials",
                          required=False, default="pubmed"),
            ToolParameter("max_results", "integer", "Maximum results to return (<=20)", required=False, default=5),
            ToolParameter("year_from", "integer", "Only include work published from this year on",
                          required=False, default=None),
        ],
        _search_literature,
    ),
    ToolDefinition(
        "get_paper",
        "Resolve a paper identifier to a full metadata card with abstract. Accepts a DOI (10.xxxx/...), an arXiv id (2401.12345), or a numeric PMID; the right API is chosen automatically.",
        [ToolParameter("identifier", "string", "DOI, arXiv id, or PMID")],
        _get_paper,
    ),
    ToolDefinition(
        "citation_lookup",
        "OpenAlex citation profile for a DOI: cited-by count, number of references, and the top 5 citing works. Use to judge a paper's influence or to enrich DOIs from a run's CITATION_DOIS export.",
        [ToolParameter("doi", "string", "DOI of the work, e.g. 10.1038/s41592-021-01238-6")],
        _citation_lookup,
    ),
]


__all__ = ["RESEARCH_TOOLS"]
