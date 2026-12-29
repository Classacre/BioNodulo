from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.ai.llm_backend import LLMConfig, LLMResponse
from bionodulo.nodes.builtin.llm_family import (
    ai_data_extraction,
    ai_image_analysis,
    ai_literature_search,
    ai_pipeline_advisor,
    ai_report_generator,
    ai_sequence_analysis,
    ai_variant_interpretation,
    llm_decision,
    llm_prompt,
)


def context(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(node_dir=tmp_path, resolve_secret=lambda _key: None)


@pytest.mark.asyncio
async def test_llm_prompt_renders_variables_and_returns_json_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []

    async def fake_call(config: LLMConfig, messages: list[dict[str, Any]], *, json_mode: bool = False) -> LLMResponse:
        calls.append({"config": config, "messages": messages, "json_mode": json_mode})
        return LLMResponse(content='{"gene": "TP53"}', model=config.model, usage={"total_tokens": 7})

    monkeypatch.setattr(llm_prompt, "call_llm", fake_call)
    response, metadata = await llm_prompt.LLMPromptNode().run(
        prompt="Analyze {{gene}}",
        variables={"gene": "TP53"},
        provider="litellm",
        model="test-model",
        json_mode=True,
    )

    assert response == '{"gene": "TP53"}'
    assert calls[0]["messages"][-1]["content"] == "Analyze TP53"
    assert calls[0]["json_mode"] is True
    assert metadata["parsed_json"] == {"gene": "TP53"}

    async def fake_plain(*_args: Any, **_kwargs: Any) -> LLMResponse:
        return LLMResponse(content="Plain response")

    monkeypatch.setattr(llm_prompt, "call_llm", fake_plain)
    plain, plain_metadata = await llm_prompt.LLMPromptNode().run(
        prompt="Summarize TP53",
        provider="litellm",
        json_mode=False,
    )
    assert plain == "Plain response"
    assert "parsed_json" not in plain_metadata


@pytest.mark.asyncio
async def test_llm_decision_accepts_only_an_allowed_structured_label(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_call(*_args: Any, **_kwargs: Any) -> LLMResponse:
        return LLMResponse(content='{"label": "pass", "confidence": 0.9, "reason": "quality"}')

    monkeypatch.setattr(llm_decision, "call_llm", fake_call)
    label, matched, payload = await llm_decision.LLMDecisionNode().run(
        input_data="Q30=94%",
        criteria="Pass if Q30 > 90%",
        labels="pass, fail",
        provider="litellm",
    )

    assert (label, matched) == ("pass", True)
    assert payload["confidence"] == 0.9


@pytest.mark.asyncio
async def test_variant_interpretation_writes_both_artifacts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    variants = tmp_path / "variants.csv"
    variants.write_text("chrom,pos,ref,alt,gene\n17,43071077,A,G,BRCA1\n", encoding="utf-8")

    calls: list[list[dict[str, Any]]] = []

    async def fake_call(
        _config: LLMConfig,
        messages: list[dict[str, Any]],
        *,
        json_mode: bool = False,
    ) -> LLMResponse:
        calls.append(messages)
        assert json_mode is True
        return LLMResponse(
            content=json.dumps(
                {
                    "interpretations": [
                        {
                            "variant_id": "17:43071077:A>G",
                            "gene": "BRCA1",
                            "pathogenicity": "uncertain",
                            "confidence": 0.4,
                            "summary": "Review curated evidence.",
                            "evidence": [],
                        }
                    ]
                }
            )
        )

    monkeypatch.setattr(ai_variant_interpretation, "call_llm", fake_call)
    with pytest.raises(ValueError, match="requires explicit retrieved or supplied"):
        await ai_variant_interpretation.AIVariantInterpretationNode().run(
            variant_table=str(variants),
            framework="ACMG",
            include_literature=True,
            provider="litellm",
            context=context(tmp_path),
        )

    result = await ai_variant_interpretation.AIVariantInterpretationNode().run(
        variant_table=str(variants),
        framework="ACMG",
        include_literature=True,
        literature_evidence="PMID:12345 curated evidence summary",
        provider="litellm",
        context=context(tmp_path),
    )

    assert Path(result["outputs"]["interpretation_json"]).is_file()
    assert Path(result["outputs"]["scores_csv"]).is_file()
    payload = json.loads(Path(result["outputs"]["interpretation_json"]).read_text(encoding="utf-8"))
    assert payload["variant_count"] == 1
    assert payload["literature_evidence_supplied"] is True
    assert len(payload["literature_evidence_sha256"]) == 64
    assert payload["interpretations"][0]["gene"] == "BRCA1"
    assert "PMID:12345 curated evidence summary" in calls[0][-1]["content"]


@pytest.mark.asyncio
async def test_sequence_analysis_reads_fasta_and_returns_structured_summary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fasta = tmp_path / "sequence.fasta"
    fasta.write_text(">seq1\nMTEYKLVVVG\n", encoding="utf-8")

    async def fake_call(*_args: Any, **_kwargs: Any) -> LLMResponse:
        return LLMResponse(content='{"summary": "One protein sequence.", "motifs": []}')

    monkeypatch.setattr(ai_sequence_analysis, "call_llm", fake_call)
    raw_json, summary = await ai_sequence_analysis.AISequenceAnalysisNode().run(
        input_fasta=str(fasta),
        analysis_type="motifs",
        molecule_type="protein",
        provider="litellm",
    )

    assert summary == "One protein sequence."
    assert json.loads(raw_json)["sequence_count"] == 1


@pytest.mark.asyncio
async def test_literature_search_uses_fake_pubmed_and_writes_attested_artifacts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_call(
        _config: LLMConfig,
        _messages: list[dict[str, Any]],
        *,
        json_mode: bool = False,
    ) -> LLMResponse:
        if json_mode:
            return LLMResponse(content='{"queries": ["TP53 cancer[Title/Abstract]"]}')
        return LLMResponse(content="TP53 evidence summary [PMID:12345].")

    async def fake_json(endpoint: str, _params: dict[str, Any], **_kwargs: Any) -> dict[str, Any]:
        if endpoint == "esearch.fcgi":
            return {"esearchresult": {"idlist": ["12345"], "querytranslation": "TP53"}}
        if endpoint == "esummary.fcgi":
            return {
                "result": {
                    "uids": ["12345"],
                    "12345": {
                        "title": "TP53 review",
                        "pubdate": "2025",
                        "fulljournalname": "Example Journal",
                        "authors": [{"name": "Smith J"}],
                        "elocationid": "doi:10.1000/example",
                    },
                }
            }
        raise AssertionError(endpoint)

    async def fake_text(_endpoint: str, _params: dict[str, Any], **_kwargs: Any) -> str:
        return (
            "<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>12345</PMID><Article><Abstract>"
            "<AbstractText>DNA damage response.</AbstractText></Abstract></Article></MedlineCitation></PubmedArticle>"
            "</PubmedArticleSet>"
        )

    monkeypatch.setattr(ai_literature_search, "call_llm", fake_call)
    monkeypatch.setattr(ai_literature_search, "_request_json", fake_json)
    monkeypatch.setattr(ai_literature_search, "_request_text", fake_text)
    result = await ai_literature_search.AILiteratureSearchNode().run(
        research_question="What does TP53 do in cancer?",
        databases="pubmed",
        search_depth="quick",
        include_abstracts=True,
        provider="litellm",
        context=context(tmp_path),
    )

    payload = result["outputs"]["papers_json"]
    assert payload["papers_found"] == 1
    assert payload["papers"][0]["pmid"] == "12345"
    assert (tmp_path / "ai_literature_search" / "papers.json").is_file()
    assert (tmp_path / "ai_literature_search" / "summary.txt").is_file()


@pytest.mark.asyncio
async def test_literature_search_advertises_only_its_implemented_pubmed_source() -> None:
    options = ai_literature_search.AILiteratureSearchNode.INPUT_TYPES()["optional"]["databases"][1]["options"]
    assert options == ["pubmed"]
    with pytest.raises(ValueError, match="databases must be one of: pubmed"):
        await ai_literature_search.AILiteratureSearchNode().run(
            research_question="TP53",
            databases="pubmed+arxiv",
            provider="litellm",
        )


@pytest.mark.asyncio
async def test_data_extraction_writes_json_and_csv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_call(*_args: Any, **_kwargs: Any) -> LLMResponse:
        return LLMResponse(content='{"genes": [{"gene_symbol": "TP53", "normalized_id": "HGNC:11998"}]}')

    monkeypatch.setattr(ai_data_extraction, "call_llm", fake_call)
    result = await ai_data_extraction.AIDataExtractionNode().run(
        input_text="TP53 regulates the DNA damage response.",
        extraction_schema="genes_variants_diseases",
        output_format="both",
        provider="litellm",
        context=context(tmp_path),
    )

    assert Path(result["outputs"]["extracted_json"]).is_file()
    assert Path(result["outputs"]["extracted_csv"]).is_file()


@pytest.mark.asyncio
async def test_pipeline_advisor_writes_selected_outputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_call(*_args: Any, **_kwargs: Any) -> LLMResponse:
        return LLMResponse(content='{"recommended_nodes": [{"node_id": "fastqc"}], "rationale": "Run QC first."}')

    monkeypatch.setattr(ai_pipeline_advisor, "call_llm", fake_call)
    result = await ai_pipeline_advisor.AIPipelineAdvisorNode().run(
        experiment_type="bulk_rnaseq",
        metadata={},
        output_format="both",
        provider="litellm",
        context=context(tmp_path),
    )

    assert Path(result["outputs"]["recommendations_json"]).is_file()
    assert Path(result["outputs"]["rationale_text"]).read_text(encoding="utf-8") == "Run QC first."


@pytest.mark.asyncio
async def test_image_analysis_builds_multimodal_request_and_fails_on_missing_input(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    image = tmp_path / "gel.png"
    image.write_bytes(bytes.fromhex("89504e470d0a1a0a"))
    calls: list[list[dict[str, Any]]] = []

    async def fake_call(
        _config: LLMConfig,
        messages: list[dict[str, Any]],
        *,
        json_mode: bool = False,
    ) -> LLMResponse:
        calls.append(messages)
        assert json_mode is True
        return LLMResponse(content='{"description": "Two visible lanes."}')

    monkeypatch.setattr(ai_image_analysis, "call_llm", fake_call)
    result = await ai_image_analysis.AIImageAnalysisNode().run(
        input_image=str(image),
        analysis_task="gel_electrophoresis",
        provider="litellm",
        context=context(tmp_path),
    )

    assert Path(result["outputs"]["analysis_json"]).is_file()
    assert calls[0][1]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
    with pytest.raises(FileNotFoundError, match="input not found"):
        await ai_image_analysis.AIImageAnalysisNode().run(
            input_image=str(tmp_path / "missing.png"),
            analysis_task="general",
            provider="litellm",
            context=context(tmp_path),
        )


@pytest.mark.asyncio
async def test_report_generator_writes_html_and_rejects_unknown_format(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_call(*_args: Any, **_kwargs: Any) -> LLMResponse:
        return LLMResponse(content="# Results\n\nQuality was acceptable.")

    monkeypatch.setattr(ai_report_generator, "call_llm", fake_call)
    result = await ai_report_generator.AIReportGeneratorNode().run(
        analysis_data="Q30=94%",
        report_title="QC Report",
        output_format="both",
        provider="litellm",
        context=context(tmp_path),
    )

    report = Path(result["outputs"]["report_html"])
    assert report.is_file()
    assert "<h1>Results</h1>" in report.read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="output_format"):
        await ai_report_generator.AIReportGeneratorNode().run(
            analysis_data="data",
            report_title="Report",
            output_format="pdf",
            provider="litellm",
        )


@pytest.mark.asyncio
async def test_structured_provider_node_rejects_malformed_json(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_call(*_args: Any, **_kwargs: Any) -> LLMResponse:
        return LLMResponse(content="not-json")

    monkeypatch.setattr(ai_data_extraction, "call_llm", fake_call)
    with pytest.raises(RuntimeError, match="malformed JSON"):
        await ai_data_extraction.AIDataExtractionNode().run(
            input_text="TP53",
            extraction_schema="genes_variants_diseases",
            provider="litellm",
        )


@pytest.mark.asyncio
async def test_data_extraction_leaves_context_and_ids_out_of_the_request_when_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts: list[str] = []

    async def fake_call(_config: LLMConfig, messages: list[dict[str, Any]], **_kwargs: Any) -> LLMResponse:
        prompts.append(messages[-1]["content"])
        return LLMResponse(content='{"genes": [{"gene_symbol": "TP53"}]}')

    monkeypatch.setattr(ai_data_extraction, "call_llm", fake_call)
    text = "TP53 regulates repair."
    for flags in ({"include_context": False, "normalize_ids": False}, {}):
        await ai_data_extraction.AIDataExtractionNode().run(
            input_text=text, provider="litellm", context=context(tmp_path), **flags
        )
    lean, full = prompts
    for field in ("context", "normalized_id", "mondo_id"):
        assert field not in lean
        assert field in full
    assert "gene_symbol" in lean
    payload = json.loads((tmp_path / "ai_data_extraction" / "extracted.json").read_text(encoding="utf-8"))
    assert payload["source_text_length"] == len(text)


def test_llm_nodes_that_changed_their_results_carry_a_cache_revision() -> None:
    for node_class in (
        ai_data_extraction.AIDataExtractionNode,
        ai_variant_interpretation.AIVariantInterpretationNode,
        llm_decision.LLMDecisionNode,
    ):
        assert node_class.CACHE_VERSION.startswith(f"{node_class.VERSION}-"), node_class.NODE_ID


@pytest.mark.asyncio
async def test_image_analysis_refuses_formats_the_providers_do_not_take(tmp_path: Path) -> None:
    for name in ("cells.tif", "cells.tiff", "cells.bmp", "figure.svg"):
        image = tmp_path / name
        image.write_bytes(b"x")
        with pytest.raises(ValueError, match="PNG, JPEG, GIF or WebP"):
            await ai_image_analysis.AIImageAnalysisNode().run(
                input_image=str(image), analysis_task="general", provider="litellm", context=context(tmp_path)
            )


def test_anthropic_default_model_is_not_a_retired_one() -> None:
    from bionodulo.nodes.builtin.llm_family.adapter import ANTHROPIC_DEFAULT_MODEL, _llm_config_from_kwargs

    config = _llm_config_from_kwargs({"provider": "anthropic", "api_key": "k"})
    assert config.model == f"anthropic/{ANTHROPIC_DEFAULT_MODEL}"
    assert "claude-3-5-sonnet" not in config.model
    assert _llm_config_from_kwargs({"provider": "anthropic", "model": "claude-opus-5-6", "api_key": "k"}).model == (
        "anthropic/claude-opus-5-6"
    )
    assert "claude-3-5-sonnet" not in ai_image_analysis._vision_model_override("anthropic", "")


@pytest.mark.asyncio
async def test_literature_search_refuses_a_year_range_with_one_end(tmp_path: Path) -> None:
    for value in ("2020:", ":2026", "2020"):
        with pytest.raises(ValueError, match="both years"):
            await ai_literature_search.AILiteratureSearchNode().run(
                research_question="TP53", year_range=value, provider="litellm", context=context(tmp_path)
            )


@pytest.mark.asyncio
async def test_literature_search_retries_an_ncbi_rate_limit_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    import httpx

    answers = [429, 200]
    urls: list[str] = []

    class FakeClient:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FakeClient":
            return self

        async def __aexit__(self, *_args: Any) -> None:
            return None

        async def get(self, url: str, params: dict[str, Any] | None = None) -> httpx.Response:
            urls.append(url)
            return httpx.Response(answers.pop(0), json={"ok": True}, request=httpx.Request("GET", url))

    async def no_wait(_seconds: float) -> None:
        return None

    monkeypatch.setattr(ai_literature_search.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(asyncio, "sleep", no_wait)
    body = await ai_literature_search._request_json("esearch.fcgi", {"db": "pubmed"})
    assert body == {"ok": True}
    assert len(urls) == 2


def test_literature_search_caps_the_wait_an_ncbi_rate_limit_answer_asks_for() -> None:
    import httpx

    request = httpx.Request("GET", "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi")
    long_wait = httpx.Response(429, headers={"Retry-After": "3600"}, request=request)
    assert ai_literature_search._rate_limit_wait(long_wait, 0) == ai_literature_search.NCBI_REQUEST_TIMEOUT_S
    short_wait = httpx.Response(429, headers={"Retry-After": "2"}, request=request)
    assert ai_literature_search._rate_limit_wait(short_wait, 0) == 2.0
    no_header = httpx.Response(429, request=request)
    assert ai_literature_search._rate_limit_wait(no_header, 1) == 2.0


@pytest.mark.asyncio
async def test_variant_interpretations_follow_their_variant_id_not_their_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    variants = tmp_path / "variants.csv"
    variants.write_text("chrom,pos,ref,alt,gene\n17,100,A,G,BRCA1\n13,200,C,T,BRCA2\n", encoding="utf-8")
    prompts: list[str] = []

    async def fake_call(_config: LLMConfig, messages: list[dict[str, Any]], **_kwargs: Any) -> LLMResponse:
        prompts.append(messages[-1]["content"])
        return LLMResponse(
            content=json.dumps(
                {
                    "interpretations": [
                        {"variant_id": "13:200:C>T", "pathogenicity": "benign", "confidence": 0.9, "summary": "second"},
                    ]
                }
            )
        )

    monkeypatch.setattr(ai_variant_interpretation, "call_llm", fake_call)
    result = await ai_variant_interpretation.AIVariantInterpretationNode().run(
        variant_table=str(variants), provider="litellm", context=context(tmp_path)
    )
    payload = json.loads(Path(result["outputs"]["interpretation_json"]).read_text(encoding="utf-8"))
    first, second = payload["interpretations"]
    assert "17:100:A>G" in prompts[0] and "13:200:C>T" in prompts[0]
    assert first["pathogenicity"] == "Unable to interpret" and first["source_variant"]["gene"] == "BRCA1"
    assert (second["variant_id"], second["pathogenicity"], second["summary"]) == ("13:200:C>T", "benign", "second")
    assert second["source_variant"]["gene"] == "BRCA2"


async def _interpret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, table: str, answers: list[Any]
) -> tuple[dict[str, Any], list[str]]:
    """The JSON the step writes for *table* when the model gives *answers*, and its warnings."""
    (tmp_path / "variants.csv").write_text(table, encoding="utf-8")
    warnings: list[str] = []

    async def fake_call(*_args: Any, **_kwargs: Any) -> LLMResponse:
        return LLMResponse(content=json.dumps({"interpretations": answers}))

    monkeypatch.setattr(ai_variant_interpretation, "call_llm", fake_call)
    step = context(tmp_path)
    step.log = lambda level, message: warnings.append(f"{level}: {message}")
    result = await ai_variant_interpretation.AIVariantInterpretationNode().run(
        variant_table=str(tmp_path / "variants.csv"), provider="litellm", context=step
    )
    return json.loads(Path(result["outputs"]["interpretation_json"]).read_text(encoding="utf-8")), warnings


@pytest.mark.asyncio
async def test_a_number_that_is_a_variants_id_is_never_read_as_a_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    benign = {"variant_id": 1, "pathogenicity": "Benign", "confidence": 0.9}
    payload, warnings = await _interpret(tmp_path, monkeypatch, "id,hgvs\n2,c.68_69del\n1,c.4837A>G\n", [benign])

    assert [(item["variant_id"], item["pathogenicity"]) for item in payload["interpretations"]] == [
        ("2", "Unable to interpret"), ("1", "Benign"),
    ]
    assert payload["unmatched_answers"] == []
    assert warnings == ["warn: 1 of 2 variants got no answer from the model and read 'Unable to interpret'"]


@pytest.mark.asyncio
async def test_a_place_number_still_counts_where_no_variant_has_it_as_its_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers = [{"variant_id": "2", "pathogenicity": "Benign"}, {"variant_id": "1", "pathogenicity": "Pathogenic"}]
    payload, warnings = await _interpret(tmp_path, monkeypatch, "id,gene\nrs1,BRCA1\nrs2,BRCA2\n", answers)

    assert [item["pathogenicity"] for item in payload["interpretations"]] == ["Pathogenic", "Benign"]
    assert payload["unmatched_answers"] == [] and warnings == []


TWO_VARIANTS = "chrom,pos,ref,alt\n17,43124028,CT,C\n7,117559590,ATCT,A\n"


@pytest.mark.asyncio
async def test_an_answer_that_names_no_variant_is_kept_and_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = {"variant_id": "chr17:43124028 CT>C", "pathogenicity": "Pathogenic", "confidence": 0.97}
    nameless = {"id": "7:117559590", "pathogenicity": "Pathogenic"}
    known = {"variant_id": "7:117559590:ATCT>A", "pathogenicity": "Pathogenic"}
    payload, warnings = await _interpret(tmp_path, monkeypatch, TWO_VARIANTS, [other, nameless, known, "text"])

    assert [item["pathogenicity"] for item in payload["interpretations"]] == ["Unable to interpret", "Pathogenic"]
    assert payload["unmatched_answers"] == [other, nameless, "text"]
    assert warnings[0].startswith(
        "warn: 3 answer(s) of the model name no variant of the table (chr17:43124028 CT>C, None, text)."
    )
    assert "1 of 2 variants got no answer" in warnings[1]


@pytest.mark.asyncio
@pytest.mark.parametrize("answers", [[], [{"variant_id": "chr17:43124028 CT>C", "pathogenicity": "Pathogenic"}]])
async def test_the_step_fails_when_no_answer_belongs_to_a_variant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answers: list[Any]
) -> None:
    with pytest.raises(ValueError, match="None of the model's answers could be matched to a variant") as refused:
        await _interpret(tmp_path, monkeypatch, TWO_VARIANTS, answers)
    if answers:
        # What was paid for can still be read.
        assert "chr17:43124028 CT>C" in str(refused.value)
        written = next(tmp_path.rglob("interpretation_json.json"))
        assert json.loads(written.read_text(encoding="utf-8"))["unmatched_answers"] == answers


@pytest.mark.asyncio
async def test_llm_decision_returns_the_label_as_the_user_wrote_it(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_call(*_args: Any, **_kwargs: Any) -> LLMResponse:
        return LLMResponse(content='{"label": "Pass", "confidence": 0.9, "reason": "quality"}')

    monkeypatch.setattr(llm_decision, "call_llm", fake_call)
    node = llm_decision.LLMDecisionNode()
    label, matched, payload = await node.run(
        input_data="Q30=94%", criteria="c", labels="PASS, FAIL", provider="litellm"
    )
    assert (label, matched, payload["label"]) == ("PASS", True, "PASS")

    async def odd_call(*_args: Any, **_kwargs: Any) -> LLMResponse:
        return LLMResponse(content='{"label": "maybe", "reason": "unsure"}')

    monkeypatch.setattr(llm_decision, "call_llm", odd_call)
    label, matched, _payload = await node.run(
        input_data="x", criteria="c", labels="PASS, FAIL", default_label="fail", provider="litellm"
    )
    assert (label, matched) == ("FAIL", False)


def test_texts_name_what_the_nodes_cut_or_cannot_know() -> None:
    report = ai_report_generator.AIReportGeneratorNode.INPUT_TYPES()["optional"]
    data = ai_report_generator.AIReportGeneratorNode.INPUT_TYPES()["required"]["analysis_data"][1]["description"]
    assert "8000" in data
    assert "5000" in report["additional_files"][1]["description"]
    assert "comma" in report["additional_files"][1]["description"]
    assert "no plots" in report["include_visualizations"][1]["description"]
    assert "node_id" in ai_pipeline_advisor.AIPipelineAdvisorNode.DESCRIPTION
