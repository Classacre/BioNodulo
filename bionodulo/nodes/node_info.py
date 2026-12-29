"""The one serializer from a node class to its ``object_info`` entry.

``scripts/gen_node_index.py`` writes ``node_metadata.json`` with
:func:`node_info`, and the registry serves live classes through it, so the
prebuilt manifest and a loaded class describe a node identically.
"""

from __future__ import annotations

import re
from typing import Any, Type

from bionodulo.contract.preflight import CLOUD_FILE_TYPES, CLOUD_FOLDER_TYPES
from bionodulo.core.credentials import is_secret_key
from bionodulo.core.files_read import is_looked_up, text_shapes
from bionodulo.core.older_inputs import older_inputs_info
from bionodulo.nodes.base import BaseNode
from bionodulo.workflow.workflow_file import ORDINARY_VALUES_UNDER_SECRET_NAMES

# Node types whose primary artifact is a figure/report and so should render
# their preview inline (a collapsible body on the node) instead of requiring a
# separate image_preview/html_preview sink. Custom nodes can opt in with a
# class attribute ``INLINE_PREVIEW = True``.
INLINE_PREVIEW_IDS: frozenset[str] = frozenset(
    {
        # Generic charts (visualization.py)
        "bar_chart",
        "line_chart",
        "scatter_plot",
        "volcano_plot",
        "ma_plot",
        "heatmap",
        "manhattan_plot",
        "coverage_plot",
        "vcf_stats_chart",
        "forest_plot",
        "circos_plot",
        "phylo_tree_viewer",
        # R / ggplot2
        "r_plot",
        "r_pheatmap",
        # Domain-standard tools that emit a single figure or HTML report.
        # (Multi-figure producers like ``scanpy_umap`` keep explicit preview nodes,
        # one per output, since an inline body can only surface one figure.)
        "quast",
        "krona",
        "nanoplot",
        "multiqc",
        "fastqc",
        "deeptools_plot_heatmap",
        "deeptools_plot_profile",
        "cnvkit_plot",
    }
)


# The inputs a person types a text into, and what makes one a choice or a path instead.
_TYPED_TEXT = frozenset({"STRING", "JSON"})
_NOT_TYPED_FREELY = ("options", "accept", "directory")


def _brings_in(node_class: Type[BaseNode], input_type: str, config: dict[str, Any]) -> str | None:
    """What an input of an input step brings into the workflow: a "file", a "folder", or None for anything else.

    Nothing stands before a step of the category "input", so the editor gives
    such an input a field for its path beside its port. Any other step gets its
    files from the step before it. The types are those a cloud run looks for
    files under; one that takes a file or a folder counts as a file.
    """
    if str(node_class.CATEGORY).strip().lower() != "input" or any(config.get(key) for key in ("options", "forceInput", "link")):
        return None
    names = {name.removesuffix("_LIST") for name in input_type.split("|")}
    if any(name in CLOUD_FILE_TYPES or name.endswith("_FILE") for name in names):
        return "file"
    if any(name in CLOUD_FOLDER_TYPES or name.endswith("_DIR") for name in names):
        return "folder"
    return None


def _is_inline_preview(node_class: Type[BaseNode]) -> bool:
    explicit = getattr(node_class, "INLINE_PREVIEW", None)
    if explicit is not None:
        return bool(explicit)
    return node_class.NODE_ID in INLINE_PREVIEW_IDS


def _node_input_spec(node_class: Type[BaseNode], name: str, spec: Any) -> tuple[str, dict[str, Any]]:
    """The frontend spec of the input ``name``, marked ``password`` when the editor must hide what is typed into it.

    The node's own ``password`` counts first, also where it is false. Without
    one, a text is hidden when its name holds a secret by the one rule for
    such names, unless its value is known to be an ordinary one. What an input
    step brings in is marked ``brings_in``.
    """
    input_type, config = to_frontend_input_spec(spec)
    if (
        "password" not in config
        and input_type in _TYPED_TEXT
        and not any(config.get(key) for key in _NOT_TYPED_FREELY)
        and is_secret_key(name)
        and name not in ORDINARY_VALUES_UNDER_SECRET_NAMES.get(node_class.NODE_ID, ())
    ):
        config["password"] = True
    if brings_in := _brings_in(node_class, input_type, config):
        config["brings_in"] = brings_in
    return (input_type, config)


def node_info(
    node_class: Type[BaseNode],
    package: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Convert a BaseNode class to frontend registry metadata.

    Args:
        node_class: The node class to convert.
        package: Manifest metadata of the custom-node package the class came
            from, if any.

    Returns:
        Dictionary consumed by the frontend node registry. Inputs keep the
        order the node declares them in: the editor lays out widgets and ports
        in that order.
    """
    input_types = node_class.INPUT_TYPES()
    node_input: dict[str, Any] = {
        section: {
            name: _node_input_spec(node_class, name, spec)
            for name, spec in input_types.get(section, {}).items()
        }
        for section in ("required", "optional", "hidden")
    }

    info = {
        "input": node_input,
        "output": list(node_class.RETURN_TYPES),
        "output_name": list(node_class.RETURN_NAMES),
        "name": node_class.NODE_ID,
        "display_name": node_class.DISPLAY_NAME or node_class.NODE_ID,
        "description": node_class.DESCRIPTION,
        "search_aliases": list(node_class.SEARCH_ALIASES),
        "category": node_class.CATEGORY,
        "output_node": node_class.OUTPUT_NODE,
        "inline_preview": _is_inline_preview(node_class),
        "visual_only": node_class.VISUAL_ONLY,
        "experimental": node_class.EXPERIMENTAL,
        "requires_external_tools": getattr(node_class, "REQUIRES_EXTERNAL_TOOLS", True),
        "requires_gpu": getattr(node_class, "REQUIRES_GPU", False),
        "version": node_class.VERSION,
        "deprecated": node_class.DEPRECATED,
        "deprecation_message": node_class.DEPRECATION_MESSAGE,
        "replaced_by": node_class.REPLACED_BY,
        "lifecycle": node_class.lifecycle_metadata(),
        "versioning": node_class.versioning_metadata(),
        "builtin": node_class.__module__.startswith("bionodulo.nodes.builtin"),
        "python_class": f"{node_class.__module__}.{node_class.__name__}",
        "git_url": node_class.GIT_URL,
        "git_commit": node_class.GIT_COMMIT,
        "required_executables": getattr(node_class, "REQUIRED_EXECUTABLES", []),
        "required_conda_packages": getattr(node_class, "REQUIRED_CONDA_PACKAGES", []),
        "required_r_packages": getattr(node_class, "REQUIRED_R_PACKAGES", []),
        "documentation_url": getattr(node_class, "DOCUMENTATION_URL", ""),
        "citation_dois": list(getattr(node_class, "CITATION_DOIS", [])),
        "citation_urls": list(getattr(node_class, "CITATION_URLS", [])),
        "citation_text": getattr(node_class, "CITATION_TEXT", ""),
    }
    # Only a step whose program may not be paid for carries this, so the editor can say it before a cloud run.
    if non_commercial := getattr(node_class, "NON_COMMERCIAL", ""):
        info["non_commercial"] = str(non_commercial)
    if older := older_inputs_info(node_class):
        info["older_inputs"] = older
    # Where a file stands in a longer text, for the files the editor sends to a cloud run.
    in_text = {name: shape for name, shape in text_shapes(node_class).items() if is_looked_up(shape)}
    if in_text:
        info["files_in_text"] = in_text
    if package is not None:
        info["custom_node_package"] = dict(package)
    if getattr(node_class, "REGISTRY_ORIGIN", None):
        info["registry_origin"] = dict(getattr(node_class, "REGISTRY_ORIGIN"))
    knowledge = getattr(node_class, "KNOWLEDGE", None)
    if knowledge is not None:
        from bionodulo.nodes.knowledge import validate_knowledge

        info["knowledge"] = validate_knowledge(knowledge, node_id=node_class.NODE_ID)
    contract = getattr(node_class, "CONTRACT_SPEC", None)
    if contract is not None and getattr(contract, "cwl_invocation", None) is not None:
        invocation = contract.cwl_invocation
        info["declarative_runtime"] = {
            "kind": "cwl_v1_2_command_line_tool",
            "contract_digest": contract.contract_digest(),
            "source_uri": invocation.source_uri,
            "verification": "unverified",
        }
    elif contract is not None and getattr(contract, "cwl_reference", None) is not None:
        reference = contract.cwl_reference
        info["declarative_runtime"] = {
            "kind": "cwl_reference_command_line_tool",
            "contract_digest": contract.contract_digest(),
            "source_uri": reference.source_uri,
            "biotools_accession": reference.biotools_accession,
            "biotools_uri": reference.biotools_uri,
            "engine_version": reference.engine_version,
            "unfulfilled_hints": list(reference.unfulfilled_hints),
            "verification": "unverified",
        }
    elif contract is not None and getattr(contract, "cwl_oci", None) is not None:
        reference = contract.cwl_oci
        info["declarative_runtime"] = {
            "kind": "cwl_oci_command_line_tool",
            "contract_digest": contract.contract_digest(),
            "source_uri": reference.source_uri,
            "source_sha256": reference.source_sha256,
            "image_platform": reference.image_platform,
            "verification": "unverified",
        }
    return info


def to_frontend_input_spec(spec: Any) -> tuple[str, dict[str, Any]]:
    type_name = spec[0] if isinstance(spec, (list, tuple)) else spec
    raw_config = spec[1] if isinstance(spec, (list, tuple)) and len(spec) > 1 else {}
    config = dict(raw_config) if isinstance(raw_config, dict) else {}
    # Node contracts use lists for selectable values and tuples for accepted
    # socket-type unions. Treating both as a combo made tuple-backed data ports
    # (for example SAM|BAM) render as widgets, so persisted template edges had
    # no React Flow handle to attach to.
    if isinstance(type_name, list):
        config.setdefault("options", list(type_name))
    elif isinstance(type_name, tuple):
        type_name = "|".join(str(member) for member in type_name)
    return (_node_type(type_name), config)


def _node_type(bionodulo_type: str | list | tuple) -> str:
    """Map BioNodulo type names to frontend socket type names.

    Args:
        bionodulo_type: BioNodulo type string (or list/tuple in edge cases).

    Returns:
        Frontend socket type string.
    """
    if isinstance(bionodulo_type, tuple):
        bionodulo_type = "|".join(str(member) for member in bionodulo_type)
    while isinstance(bionodulo_type, list):
        bionodulo_type = bionodulo_type[0] if len(bionodulo_type) > 0 else "STRING"
    if not isinstance(bionodulo_type, str):
        bionodulo_type = str(bionodulo_type)
    if "," in bionodulo_type or "|" in bionodulo_type:
        members = [member.strip() for member in bionodulo_type.replace(",", "|").split("|")]
        if not members or any(not member for member in members):
            return "STRING"
        if any(member != "ANY" and re.fullmatch(r"[A-Z][A-Z0-9_]*", member) is None for member in members):
            return "STRING"
        # The editor treats ``|`` as a socket union. Preserve semantic types
        # from builtin and custom nodes instead of maintaining a fragile list
        # that silently demotes new artifact types to editable strings.
        return "|".join(dict.fromkeys("*" if member == "ANY" else member for member in members))
    if bionodulo_type == "ANY":
        return "*"
    if re.fullmatch(r"[A-Z][A-Z0-9_]*", bionodulo_type):
        return bionodulo_type
    return "STRING"
