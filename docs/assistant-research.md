# AI Assistant Research Tools

The BioNodulo AI assistant can search and resolve the scholarly literature
directly from chat. All sources are free and keyless — no API keys are
required anywhere.

## Tools

| Tool | Source | Returns |
| --- | --- | --- |
| `search_literature(query, source, max_results, year_from)` | chosen by `source` | Search results from one index (below) |
| `get_paper(identifier)` | routed automatically | Metadata card + abstract for a DOI, arXiv id, or PMID |
| `citation_lookup(doi)` | OpenAlex | Cited-by count, references count, top 5 citing works |

`search_literature` returns at most 20 results (5 by default). Its `source`:

| `source` | Index | Each result |
| --- | --- | --- |
| `pubmed` (default) | NCBI E-utilities | PMID, title, authors, journal, year, DOI, abstract, free full-text link; an `access_note` when the paper is likely paywalled |
| `openalex` | OpenAlex | Title, first 3 authors, year, venue, DOI, citation count, open-access PDF, abstract |
| `europepmc` | Europe PMC | PubMed plus bioRxiv/medRxiv preprints (`source` `PPR`), abstract, open-access flag |
| `arxiv` | arXiv API | arXiv id, title, authors, published, summary, PDF URL |
| `clinicaltrials` | ClinicalTrials.gov v2 | NCT id, title, status, phase, lead sponsor |

`year_from` restricts PubMed, OpenAlex and Europe PMC searches at the source
and filters arXiv results by publication year; ClinicalTrials.gov results say
that it was not applied.

`get_paper` routes identifiers automatically: `10.xxxx/...` (or a
`https://doi.org/...` URL) goes to OpenAlex, `2401.12345`-style ids go to
arXiv, and bare numbers go to PubMed.

`citation_lookup` complements the workflow `CITATION_DOIS` export: DOIs
collected from a run's tool citations can be enriched with live citation
counts and the most influential citing works.

## Behavior

- Handlers are async and share one `httpx.AsyncClient` per call (30 s
  timeout). httpx is imported on first use, not when the server starts.
- Requests are throttled per host (OpenAlex ~10 req/s, NCBI 3 req/s, arXiv one
  request per 3 s) in the spirit of the nim_family rate limiting.
- API failures return structured `{"error": ...}` results rather than raising,
  so the assistant can report the failure and continue.
- Parsing is stdlib-only: JSON plus `xml.etree` for the arXiv Atom feed and
  PubMed abstracts — no new runtime dependencies.

Implementation: `bionodulo/ai/research_tools.py`, registered in
`bionodulo/ai/tools.py`; tests in `tests/ai/test_research_tools.py` and
`tests/ai/test_ai_literature.py`.
