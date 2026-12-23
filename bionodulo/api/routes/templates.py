"""The workflow templates shipped with the app: the listing, each template, and its thumbnail."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from bionodulo.core.paths import safe_child
from bionodulo.workflow.ui_nodes import is_ui_only

router = APIRouter()

TEMPLATES_DIR = Path(__file__).resolve().parents[3] / "templates"


def _derive_category(name: str, description: str, tools: list[str]) -> str:
    text = (name + " " + description).lower()
    tool_text = " ".join(tools).lower()
    combined = text + " " + tool_text
    if any(k in combined for k in ("single cell", "cell ranger", "cellranger", "10x")):
        return "Single Cell"
    if any(k in combined for k in ("rna-seq", "rnaseq", "expression", "deseq2", "salmon", "kallisto", "featurecounts", "stringtie")):
        return "RNA-Seq"
    if any(k in combined for k in ("variant", "vcf", "gatk", "freebayes", "bcftools", "haplotypecaller")):
        return "Variant"
    if any(k in combined for k in ("metagenom", "microbial", "kraken", "metaphlan", "bracken", "humann")):
        return "Metagenomics"
    if any(k in combined for k in ("assembly", "spades", "megahit", "quast")):
        return "Assembly"
    if any(k in combined for k in ("phylo", "tree", "iq-tree", "mafft")):
        return "Phylogenetics"
    if any(k in combined for k in ("chip", "atac", "macs2")):
        return "ChIP-Seq"
    if any(k in combined for k in ("fastq", "qc", "fastqc", "multiqc", "fastp", "trimmomatic")):
        return "QC"
    if any(k in combined for k in ("visualization", "ggplot", "plot", "heatmap", "image_preview", "r_plot", "r_pheatmap")):
        return "Visualization"
    if any(k in combined for k in ("biopython", "blast", "sequence", "seqio", "translate", "biostrings")):
        return "Sequence"
    if any(k in combined for k in ("wgs", "whole genome")):
        return "WGS"
    if any(k in combined for k in ("align", "bwa", "bowtie", "minimap", "star", "hisat")):
        return "Alignment"
    return "Other"


def _derive_tags(name: str, description: str, tools: list[str]) -> list[str]:
    text = (name + " " + description).lower()
    tags: set[str] = set()
    keywords = [
        (["qc", "fastq", "quality", "fastqc", "multiqc"], "qc"),
        (["rna", "expression", "deseq2", "salmon", "kallisto"], "rna"),
        (["variant", "vcf", "snp", "gatk", "freebayes"], "variant"),
        (["assembly", "genome", "spades", "megahit"], "assembly"),
        (["phylo", "tree", "alignment", "mafft", "iqtree"], "phylo"),
        (["chip", "epigenetics", "peak", "macs2"], "chip"),
        (["meta", "taxonomy", "microbiome", "kraken", "metaphlan"], "meta"),
        (["sc", "10x", "single cell", "cell ranger", "cellranger"], "sc"),
        (["visualization", "plot", "ggplot", "heatmap", "image"], "viz"),
        (["sequence", "blast", "biopython", "seqio", "translate"], "sequence"),
        (["r", "ggplot2", "pheatmap", "deseq2"], "r"),
        (["wgs", "whole genome"], "wgs"),
        (["align", "bwa", "bowtie", "minimap", "star"], "align"),
    ]
    for group, tag in keywords:
        for kw in group:
            if kw in text:
                tags.add(tag)
                break
    for tool in tools:
        tags.add(tool.lower())
    return sorted(tags)


# Cache for the workflow-templates listing, keyed by templates directory.
# Invalidated when the directory fingerprint (entry count, max mtime) changes.
_workflow_templates_cache: dict[Path, tuple[tuple[int, float], dict[str, Any]]] = {}


def _workflow_templates_fingerprint(templates_dir: Path) -> tuple[int, float] | None:
    """Return ``(entry_count, max_mtime)`` for *templates_dir*, or None if missing."""
    if not templates_dir.exists():
        return None
    entries = list(templates_dir.iterdir())
    max_mtime = 0.0
    for entry in entries:
        try:
            mtime = entry.stat().st_mtime
        except OSError:
            continue
        if mtime > max_mtime:
            max_mtime = mtime
    return len(entries), max_mtime


def _scan_workflow_templates(templates_dir: Path) -> dict[str, Any]:
    """Read and summarize every template JSON in *templates_dir* (blocking)."""
    templates: list[dict[str, Any]] = []

    for entry in sorted(templates_dir.iterdir()):
        if entry.suffix.lower() == ".json":
            try:
                data = json.loads(entry.read_text(encoding="utf-8"))
                nodes = data.get("nodes", []) or []
                if isinstance(nodes, dict):
                    nodes = list(nodes.values())

                name = data.get("name", entry.stem.replace("_", " ").title())
                description = data.get("description", "")

                # Use explicit metadata if provided, otherwise auto-derive
                tools = data.get("tools")
                if tools is None:
                    tools = sorted({n.get("type", "") for n in nodes if n.get("type") and not is_ui_only(n.get("type"))})

                category = data.get("category")
                if category is None:
                    category = _derive_category(name, description, tools)

                tags = data.get("tags")
                if tags is None:
                    tags = _derive_tags(name, description, tools)

                preview_steps = [
                    (node.get("ui") or {}).get("title") or str(node.get("type", "")).replace("_", " ")
                    for node in nodes
                    if node.get("type") and not is_ui_only(node.get("type"))
                ][:5]

                thumbnail_path = entry.with_suffix(".png")
                thumbnail_url = f"/api/workflow_templates/{entry.name}/thumbnail.png" if thumbnail_path.exists() else None

                templates.append({
                    "id": entry.stem,
                    "name": name,
                    "filename": entry.name,
                    "description": description,
                    "node_count": sum(1 for n in nodes if not is_ui_only(n.get("type"))),
                    "tools": tools,
                    "category": category,
                    "tags": tags,
                    "preview_steps": preview_steps,
                    "thumbnail_url": thumbnail_url,
                })
            except (json.JSONDecodeError, OSError):
                templates.append({
                    "id": entry.stem,
                    "name": entry.stem.replace("_", " ").title(),
                    "filename": entry.name,
                    "description": "",
                    "node_count": 0,
                    "tools": [],
                    "category": "Other",
                    "tags": [],
                })

    return {"templates": templates, "count": len(templates)}


@router.get("/workflow_templates")
async def list_workflow_templates() -> dict[str, Any]:
    """List available workflow templates."""
    templates_dir = TEMPLATES_DIR
    fingerprint = await asyncio.to_thread(_workflow_templates_fingerprint, templates_dir)
    if fingerprint is None:
        return {"templates": [], "count": 0}

    cached = _workflow_templates_cache.get(templates_dir)
    if cached is None or cached[0] != fingerprint:
        payload = await asyncio.to_thread(_scan_workflow_templates, templates_dir)
        cached = (fingerprint, payload)
        _workflow_templates_cache[templates_dir] = cached
    return cached[1]


def _workflow_template_path(filename: str) -> Path:
    """Resolve a bundled template JSON by file name; 400 for anything else."""
    try:
        target = safe_child(TEMPLATES_DIR, filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid template name") from exc
    if target.suffix.lower() != ".json":
        raise HTTPException(status_code=400, detail="Invalid template name")
    return target


@router.get("/workflow_templates/{filename}")
async def get_workflow_template(filename: str) -> dict[str, Any]:
    """Return a specific workflow template JSON."""
    target = _workflow_template_path(filename)

    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Template not found")

    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise HTTPException(status_code=500, detail=f"Invalid template JSON: {exc}")

    return data


@router.get("/workflow_templates/{filename}/thumbnail.png")
async def get_workflow_template_thumbnail(filename: str) -> FileResponse:
    """Return the PNG thumbnail for a template (workflow JSON is embedded in tEXt)."""
    json_path = _workflow_template_path(filename)
    if not json_path.exists() or not json_path.is_file():
        raise HTTPException(status_code=404, detail="Template not found")
    thumbnail = json_path.with_suffix(".png")
    if not thumbnail.exists():
        raise HTTPException(status_code=404, detail="Thumbnail not generated; run scripts/relayout_templates.py")
    return FileResponse(
        path=thumbnail,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=300"},
    )
