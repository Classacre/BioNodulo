"""LLM-assisted interpretation of explicit variant tables."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Any

from .adapter import (
    LiteLLMNode,
    _llm_config_from_kwargs,
    _messages,
    _node_output_dir,
    call_llm,
    require_artifacts,
    safe_json_parse,
    validate_choice,
)

# What a variant reads the model gave no answer for.
NOT_INTERPRETED = "Unable to interpret"


class AIVariantInterpretationNode(LiteLLMNode):
    """Interpret tabular variant annotations with an LLM."""

    NODE_ID = "ai_variant_interpretation"
    DISPLAY_NAME = "AI Variant Interpretation"
    CATEGORY = "ai"
    DESCRIPTION = "Use an LLM to interpret annotated variants with ACMG-style clinical context."
    SEARCH_ALIASES = ["variant", "interpretation", "pathogenicity", "clinical", "acmg", "significance", "vcf"]
    RETURN_TYPES = ("JSON", "CSV")
    RETURN_NAMES = ("interpretation_json", "scores_csv")
    REQUIRES_EXTERNAL_TOOLS = False
    REQUIRED_CONDA_PACKAGES = ["litellm", "pandas"]
    EXPERIMENTAL = True
    CACHE_VERSION = "1.87.1-unix-line-ends"
    AUDIT_STATUS = "contract-checked-no-provider-execution"
    ACMG_GUIDELINE_VERSION = "2015"
    ACMG_GUIDELINE_DOI = "10.1038/gim.2015.30"
    ACMG_GUIDELINE_URL = "https://doi.org/10.1038/gim.2015.30"
    CITATION_DOIS = [ACMG_GUIDELINE_DOI]
    CITATION_URLS = [ACMG_GUIDELINE_URL]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "variant_table": ("FILE", {"description": "CSV or TSV table with variant annotations"}),
            },
            "optional": {
                "framework": ("STRING", {"default": "ACMG", "options": ["ACMG", "research", "clinical_actionable"]}),
                "gene_context": (
                    "STRING",
                    {"default": "", "multiline": True, "description": "Optional disease or panel context"},
                ),
                "include_literature": (
                    "BOOLEAN",
                    {
                        "default": False,
                        "description": "Use only explicitly supplied literature_evidence; no retrieval is performed",
                    },
                ),
                "literature_evidence": (
                    "STRING",
                    {
                        "default": "",
                        "multiline": True,
                        "description": "Retrieved or curated evidence with identifiers/citations",
                    },
                ),
                "max_variants": ("INT", {"default": 50, "min": 1, "max": 500}),
                "provider": (["openai", "anthropic", "openrouter", "litellm", "custom"], {"default": "openai"}),
                "model": ("STRING", {"default": "", "description": "Provider model name"}),
                "api_key": ("STRING", {"default": "", "password": True, "description": "Optional API key override"}),
                "api_base": ("STRING", {"default": "", "description": "Optional compatible API base URL"}),
                "temperature": ("FLOAT", {"default": 0.2, "min": 0.0, "max": 1.0, "step": 0.05}),
                "max_tokens": ("INT", {"default": 4096, "min": 256, "max": 128000, "step": 1}),
                "timeout": ("FLOAT", {"default": 60.0, "min": 1.0, "max": 600.0, "step": 1.0}),
            },
            "hidden": {
                "context": ("CONTEXT", {}),
            },
        }

    async def run(self, **kwargs: Any) -> dict[str, Any]:
        context = kwargs.pop("context", None)
        out_dir = _node_output_dir(self, context)
        json_path = out_dir / "interpretation_json.json"
        csv_path = out_dir / "scores_csv.csv"

        variants = _read_variant_table(kwargs.get("variant_table", ""), int(kwargs.get("max_variants", 50) or 50))
        framework = validate_choice(
            kwargs.get("framework", "ACMG"),
            "framework",
            ("ACMG", "research", "clinical_actionable"),
        )
        gene_context = str(kwargs.get("gene_context", "") or "")
        include_literature = bool(kwargs.get("include_literature", False))
        literature_evidence = _literature_evidence_text(kwargs.get("literature_evidence", ""))
        if include_literature and not literature_evidence:
            raise ValueError(
                "include_literature requires explicit retrieved or supplied literature_evidence; "
                "this node does not retrieve evidence"
            )

        if variants:
            config = _llm_config_from_kwargs(kwargs)
            messages = _variant_interpretation_messages(
                variants=variants,
                framework=framework,
                gene_context=gene_context,
                include_literature=include_literature,
                literature_evidence=literature_evidence,
            )
            response = await call_llm(config, messages, json_mode=True)
            parsed = safe_json_parse(response.content)
            interpretations, unmatched, answered = _normalise_interpretations(parsed, variants)
            usage = response.usage
            model = response.model or config.model
        else:
            interpretations, unmatched, answered = [], [], 0
            usage = {}
            model = ""

        payload = {
            "variant_table": str(kwargs.get("variant_table", "")),
            "variant_count": len(variants),
            "framework": framework,
            "gene_context": gene_context,
            "include_literature": include_literature,
            "literature_evidence_supplied": bool(literature_evidence),
            "literature_evidence_sha256": (
                hashlib.sha256(literature_evidence.encode("utf-8")).hexdigest() if literature_evidence else ""
            ),
            "model": model,
            "usage": usage,
            "interpretations": interpretations,
            "unmatched_answers": unmatched,
            "disclaimer": (
                "AI-generated variant interpretations are decision support only and require validation "
                "against curated resources and qualified clinical review."
            ),
        }
        json_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        if variants:
            _report_the_matching(context, len(variants), answered, unmatched, json_path)
        _write_scores_csv(csv_path, interpretations)
        require_artifacts(json_path, csv_path)
        return {"outputs": {"interpretation_json": str(json_path), "scores_csv": str(csv_path)}}


def _read_variant_table(path_value: Any, max_variants: int) -> list[dict[str, str]]:
    path = Path(str(path_value))
    if not path.exists():
        raise FileNotFoundError(f"Variant table not found: {path}")
    text = path.read_text(encoding="utf-8-sig")
    if not text.strip():
        return []
    sample = text[:4096]
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters="\t,;").delimiter
    except csv.Error:
        delimiter = "\t" if sample.count("\t") >= sample.count(",") else ","
    reader = csv.DictReader(text.splitlines(), delimiter=delimiter)
    variants: list[dict[str, str]] = []
    for row in reader:
        normalized = {str(key or "").strip(): str(value or "").strip() for key, value in row.items()}
        if any(normalized.values()):
            variants.append(normalized)
        if len(variants) >= max_variants:
            break
    return variants


def _variant_interpretation_messages(
    *,
    variants: list[dict[str, str]],
    framework: str,
    gene_context: str,
    include_literature: bool,
    literature_evidence: str,
) -> list[dict[str, str]]:
    variant_lines = []
    for index, variant in enumerate(variants, start=1):
        fields = ", ".join(f"{key}={value}" for key, value in variant.items() if value)
        variant_lines.append(f"{index}. variant_id={_variant_id(variant)}, {fields}")
    literature_instruction = (
        "Use only the supplied literature evidence below; cite its explicit identifiers and do not add other sources."
        if include_literature
        else "Do not use or invent literature references; use only the supplied variant table context."
    )
    evidence_section = f"\nSupplied literature evidence:\n{literature_evidence}\n" if include_literature else ""
    prompt = (
        f"Interpret these variants using the {framework} framework.\n"
        f"Gene or disease context: {gene_context or 'general variant interpretation'}.\n"
        f"{literature_instruction}\n\n"
        "Variants:\n"
        f"{chr(10).join(variant_lines)}\n"
        f"{evidence_section}\n"
        "Return a JSON object with an interpretations array. Each item must include variant_id, gene, "
        "pathogenicity, confidence, summary, and evidence. Copy variant_id exactly as given for the variant."
    )
    return _messages(
        system_prompt=(
            "You are a clinical bioinformatics assistant. Provide cautious, evidence-based variant interpretation "
            "and avoid definitive clinical claims without sufficient evidence."
        ),
        prompt=prompt,
    )


def _literature_evidence_text(value: Any) -> str:
    if isinstance(value, (dict, list)):
        return json.dumps(value, indent=2, sort_keys=True)
    return str(value or "").strip()


def _normalise_interpretations(
    parsed: dict[str, Any], variants: list[dict[str, str]]
) -> tuple[list[dict[str, Any]], list[Any], int]:
    """One interpretation for each variant, the answers that belong to no variant, and how many variants got one."""
    raw_items = parsed.get("interpretations", []) if isinstance(parsed, dict) else []
    if not isinstance(raw_items, list):
        raw_items = []

    # An answer belongs to the variant whose id it names, however the model ordered, skipped or added items. The
    # place number the prompt printed counts as well, unless a variant of the table has that number as its id.
    answers: dict[str, list[dict[str, Any]]] = {}
    for item in raw_items:
        if isinstance(item, dict) and str(item.get("variant_id") or "").strip():
            answers.setdefault(str(item["variant_id"]).strip(), []).append(item)
    ids = {_variant_id(variant) for variant in variants}
    used: set[int] = set()

    interpretations: list[dict[str, Any]] = []
    for index, variant in enumerate(variants):
        variant_id, place = _variant_id(variant), str(index + 1)
        waiting = answers.get(variant_id) or (answers.get(place) if place not in ids else None) or []
        raw: dict[str, Any] = {}
        if waiting:
            raw = waiting.pop(0)
            used.add(id(raw))
        interpretations.append(
            {
                "variant_id": variant_id,
                "gene": str(raw.get("gene") or variant.get("gene") or variant.get("Gene") or ""),
                "pathogenicity": str(raw.get("pathogenicity") or NOT_INTERPRETED),
                "confidence": _coerce_confidence(raw.get("confidence")),
                "summary": str(raw.get("summary") or raw.get("justification") or ""),
                "evidence": raw.get("evidence", []),
                "source_variant": variant,
            }
        )
    return interpretations, [item for item in raw_items if id(item) not in used], len(used)


def _report_the_matching(context: Any, variants: int, answered: int, unmatched: list[Any], json_path: Path) -> None:
    """Say in the log which answers were left over and how many variants got none; refuse when none was matched."""
    names = (str(item.get("variant_id")) if isinstance(item, dict) else str(item) for item in unmatched[:5])
    named = ", ".join(name[:60] for name in names)
    if not answered:
        raise ValueError(
            "None of the model's answers could be matched to a variant of the table: "
            + (f"they name {named}. They are in {json_path}" if unmatched else "it gave none")
        )
    if unmatched:
        _warn(
            context,
            f"{len(unmatched)} answer(s) of the model name no variant of the table ({named}). They are in the JSON "
            "output under unmatched_answers",
        )
    if answered < variants:
        _warn(
            context,
            f"{variants - answered} of {variants} variants got no answer from the model and read '{NOT_INTERPRETED}'",
        )


def _warn(context: Any, message: str) -> None:
    if hasattr(context, "log"):
        context.log("warn", message)


def _variant_id(variant: dict[str, str]) -> str:
    chrom = variant.get("chrom") or variant.get("CHROM") or variant.get("#CHROM") or ""
    pos = variant.get("pos") or variant.get("POS") or ""
    ref = variant.get("ref") or variant.get("REF") or ""
    alt = variant.get("alt") or variant.get("ALT") or ""
    if chrom and pos and ref and alt:
        return f"{chrom}:{pos}:{ref}>{alt}"
    return variant.get("id") or variant.get("ID") or "variant"


def _coerce_confidence(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _write_scores_csv(path: Path, interpretations: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["variant_id", "gene", "pathogenicity", "confidence", "summary"], lineterminator="\n")
        writer.writeheader()
        for interpretation in interpretations:
            writer.writerow(
                {
                    "variant_id": interpretation.get("variant_id", ""),
                    "gene": interpretation.get("gene", ""),
                    "pathogenicity": interpretation.get("pathogenicity", ""),
                    "confidence": interpretation.get("confidence", 0.0),
                    "summary": interpretation.get("summary", ""),
                }
            )
