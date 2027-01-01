"""Deterministic embedded HTML report contract."""

from __future__ import annotations

import base64
import csv
import html
import mimetypes
import os
from pathlib import Path
from typing import Any

from .adapter import (
    MISSING_HEADING,
    ReportingNode,
    missing_lines,
    node_output_path,
    normalise_file_list,
    path_value,
    read_table_rows,
    section_names,
    theme_tokens,
    with_gaps,
)


def _render_text_sections(value: str) -> list[tuple[str, str]]:
    sections: list[tuple[str, str]] = []
    for index, section in enumerate(str(value or "").split("\n---\n")):
        stripped = section.strip()
        if not stripped:
            continue
        title = f"Text Section {index + 1}"
        lines = stripped.splitlines()
        if lines and lines[0].startswith("#"):
            title = lines[0].lstrip("#").strip() or title
            lines = lines[1:]
        body = "<br>\n".join(html.escape(line) for line in lines)
        sections.append((title, f'<div class="section-text">{body}</div>'))
    return sections


_MAX_SHOWN_NAME = 200
_WEB_PAGE_SUFFIXES = frozenset({".html", ".htm"})
_GZIP_MARK = b"\x1f\x8b"


def _input_paths(item: Any) -> list[str]:
    """The paths one linked value or one typed text names, none when it is empty.

    A path that exists is one place, a comma in its name included; any other
    text is a comma-separated list.
    """
    text = path_value(item)
    if not text:
        # An empty output of another step, or a value that is no path at all.
        return [] if item is None or isinstance(item, (str, bytes)) else [str(item)]
    if os.path.exists(text):
        return [text]
    return [piece.strip() for piece in text.split(",") if piece.strip()]


def _input_files(value: Any) -> list[Path | None]:
    """The files of one input in the order of its links, or of the comma-separated text.

    Among several values an empty one is None: it has no section, but the
    section names go by position, so it keeps its place. A file that is not
    there fails the step when it was the only value, as a wrong path typed by
    hand should. Among several values it is kept for the report to name.
    """
    if isinstance(value, set):
        items = sorted(value, key=str)
    else:
        items = list(value) if isinstance(value, (list, tuple)) else [value]
    if len(items) <= 1:
        paths = [path for item in items for path in _input_paths(item)]
        for path in paths:
            if not os.path.exists(path):
                normalise_file_list([path])
        return [Path(path) for path in paths]

    files: list[Path | None] = []
    for item in items:
        paths = _input_paths(item)
        if len(paths) > 1 and not any(os.path.exists(path) for path in paths):
            # One file that was never written, in a folder with a comma in its name.
            paths = [path_value(item)]
        files.extend(Path(path) for path in paths)
        if not paths:
            files.append(None)
    return files


def named_files(kwargs: dict[str, Any], context: Any) -> tuple[list[Path | None], int, list[str]]:
    """The files of a report, its pictures first, how many are pictures, and the names the person gave them.

    A name belongs to a place in the list of linked files, also when a file did
    not arrive. Where one of the links would have brought a list of unknown
    length, the names for what comes behind it are left out, so that no result
    gets the name of another.
    """
    names = section_names(kwargs.get("section_names", ""))
    files: list[Path | None] = []
    pictures = 0
    for name in ("images", "tables"):
        values, known = with_gaps(kwargs.get(name, ""), context, name)
        if known is not None:
            sure = sum(max(1, len(_input_paths(value))) for value in values[:known])
            names = names[: len(files) + sure]
        # The only value of an input did not arrive: it has a place all the same.
        files.extend([None] if values == [None] else _input_files(values))
        if name == "images":
            pictures = len(files)
    return files, pictures, names


def _shorten(text: str) -> str:
    return text if len(text) <= _MAX_SHOWN_NAME else f"{text[:_MAX_SHOWN_NAME]}…"


def _shown_path(path: Path, context: Any) -> str:
    """How the report names *path*: a file of a run from its step's folder on, any other by its name alone.

    Two steps of a kind write files of the same name, so the name alone does
    not say which result it is. The folders of the person's computer stay out
    of a report that is made to be passed on.
    """
    absolute = Path(os.path.abspath(path))
    executor: Any = getattr(context, "executor", None)
    if hasattr(executor, "folder_of_run"):
        # An exported pipeline keeps the folders of its steps in another place than a run.
        own_run = Path(os.path.abspath(executor.folder_of_run(str(getattr(context, "run_id", "")))))
        if absolute != own_run and absolute.is_relative_to(own_run):
            return _shorten(absolute.relative_to(own_run).as_posix())
    workspace_dir = getattr(context, "workspace_dir", None) if context is not None else None
    if workspace_dir:
        runs = Path(os.path.abspath(workspace_dir)) / "runs"
        readings = [(absolute, runs)]
        try:
            readings.append((absolute.resolve(), runs.resolve()))
        except (OSError, RuntimeError, ValueError):
            pass
        for place, folder in readings:
            if place.is_relative_to(folder):
                in_run = place.relative_to(folder).parts[1:]
                if in_run:
                    return _shorten("/".join(in_run))
    return _shorten(absolute.name or "/")


def _not_shown(shown: str, reason: str) -> str:
    return f'<p class="section-text">{html.escape(shown)} {html.escape(reason)}</p>'


def _refusal(path: Path, wanted: str) -> str | None:
    """Why *path* cannot stand in the report as a *wanted* (a table or a picture), or None."""
    if not os.path.exists(path):
        return "is not there: the step before this one named it but did not write it."
    if path.is_dir():
        kind = "a folder"
    elif not path.is_file():
        kind = "a device"
    elif path.suffix.lower() in _WEB_PAGE_SUFFIXES:
        kind = "a web page"
    elif wanted == "picture":
        if path.suffix.lower() != ".pdf":
            return None
        kind = "a PDF"
    else:
        with path.open("rb") as handle:
            head = handle.read(8192)
        if not head.startswith(_GZIP_MARK) and b"\0" not in head:
            return None
        kind = "a compressed or binary file"
    return f"is {kind}, not a {wanted}. Open it from the step that wrote it."


def _render_image(path: Path, shown: str) -> str:
    refusal = _refusal(path, "picture")
    if refusal is not None:
        return _not_shown(shown, refusal)
    mime_type = "image/svg+xml" if path.suffix.lower() == ".svg" else mimetypes.guess_type(path.name)[0]
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return (
        '<figure class="report-figure">'
        f'<img src="data:{mime_type or "application/octet-stream"};base64,{encoded}" '
        f'alt="{html.escape(path.stem, quote=True)}">'
        f"<figcaption>{html.escape(shown)}</figcaption>"
        "</figure>"
    )


def _render_table(path: Path, shown: str, max_rows: int) -> str:
    refusal = _refusal(path, "table")
    if refusal is not None:
        return _not_shown(shown, refusal)
    try:
        header, body = read_table_rows(path, max_body_rows=max_rows)
    except csv.Error:
        return _not_shown(shown, "could not be read as a table. Open it from the step that wrote it.")
    thead = "".join(f"<th>{html.escape(cell)}</th>" for cell in header)
    tbody = "".join(
        "<tr>" + "".join(f"<td>{html.escape(cell)}</td>" for cell in row) + "</tr>"
        for row in body
    )
    return (
        '<div class="table-wrap"><table>'
        f"<thead><tr>{thead}</tr></thead><tbody>{tbody}</tbody>"
        "</table></div>"
        f'<p class="report-meta">{html.escape(shown)}</p>'
    )


class HTMLReportNode(ReportingNode):
    """Generate a self-contained report from bounded tables, images, and text."""

    NODE_ID = "html_report"
    DISPLAY_NAME = "HTML Report"
    DESCRIPTION = "Generate multi-section HTML reports from images, tables, and text."
    SEARCH_ALIASES = ["html report", "report", "interactive report", "multiqc-like", "summary report", "dashboard"]
    RETURN_TYPES = ("HTML_REPORT",)
    RETURN_NAMES = ("html_report",)
    OUTPUT_NODE = True
    DOCUMENTATION_URL = "https://docs.python.org/3.12/library/html.html"
    UPSTREAM_SOURCE = "Lib/html/__init__.py; Lib/base64.py; Lib/csv.py; Lib/mimetypes.py"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {"title": ("STRING", {"default": "BioNodulo Analysis Report"})},
            "optional": {
                "images": (
                    "FILE",
                    {
                        "default": "",
                        "multiple": True,
                        "description": "Image files to embed, from one or more links or as comma-separated text",
                    },
                ),
                "tables": (
                    "FILE",
                    {
                        "default": "",
                        "multiple": True,
                        "description": "CSV/TSV tables to include, from one or more links or as comma-separated text",
                    },
                ),
                "text_sections": ("STRING", {"default": "", "multiline": True}),
                "section_names": ("STRING", {"default": ""}),
                "theme": ("STRING", {"default": "light", "options": ["light", "dark"]}),
                "include_toc": ("BOOLEAN", {"default": True}),
                "max_table_rows": ("INT", {"default": 100, "min": 1, "max": 1000}),
                "custom_css": ("STRING", {"default": "", "multiline": True}),
            },
            "hidden": {},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        theme = str(inputs.get("theme", "light") or "light").strip().lower()
        if theme not in {"light", "dark"}:
            return f"Unsupported HTML report theme: {theme}"
        max_rows = inputs.get("max_table_rows", 100)
        if isinstance(max_rows, bool) or not isinstance(max_rows, int) or not 1 <= max_rows <= 1000:
            return "Input 'max_table_rows' must be an integer from 1 to 1000"
        if "<" in str(inputs.get("custom_css", "") or ""):
            return "Input 'custom_css' cannot contain '<'"
        return True

    async def run(self, **kwargs: Any) -> dict[str, Any]:
        context = kwargs.pop("context", None)
        validation = self.VALIDATE_INPUTS(kwargs)
        if validation is not True:
            raise ValueError(str(validation))
        title = str(kwargs.get("title", "BioNodulo Analysis Report") or "BioNodulo Analysis Report")
        theme = str(kwargs.get("theme", "light") or "light").strip().lower()
        tokens = theme_tokens(theme)
        files, pictures, names = named_files(kwargs, context)
        max_rows = int(kwargs.get("max_table_rows", 100))

        sections = _render_text_sections(str(kwargs.get("text_sections", "") or ""))
        missing = missing_lines(context)
        if missing:
            items = "".join(f"<li>{html.escape(line)}</li>" for line in missing)
            sections.insert(0, (MISSING_HEADING, f'<ul class="section-text">{items}</ul>'))
        for index, path in enumerate(files):
            if path is None:
                continue
            shown = _shown_path(path, context)
            name = names[index] if index < len(names) else _shorten(path.stem) or shown
            body = _render_image(path, shown) if index < pictures else _render_table(path, shown, max_rows)
            sections.append((name, body))

        section_html = "".join(
            f'<section id="section-{index}" class="report-section" '
            f'data-section="{html.escape(name, quote=True)}">'
            f"<h2>{html.escape(name)}</h2>{body}</section>"
            for index, (name, body) in enumerate(sections)
        )
        toc = ""
        if bool(kwargs.get("include_toc", True)) and sections:
            items = "".join(
                f'<li><a href="#section-{index}">{html.escape(name)}</a></li>'
                for index, (name, _) in enumerate(sections)
            )
            toc = f'<nav class="report-toc"><h2>Contents</h2><ul>{items}</ul></nav>'
        custom_css = str(kwargs.get("custom_css", "") or "")

        document = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<style>
:root {{ color-scheme: {theme}; }}
body {{ margin: 0; background: {tokens["bg"]}; color: {tokens["text"]}; font-family: system-ui, sans-serif; }}
.report-container {{ max-width: 1180px; margin: 0 auto; padding: 28px; }}
header {{ border-bottom: 1px solid {tokens["border"]}; margin-bottom: 20px; padding-bottom: 14px; }}
h1 {{ margin: 0 0 8px; font-size: 30px; }}
h2 {{ margin: 0 0 14px; font-size: 19px; }}
.report-meta {{ color: {tokens["muted"]}; font-size: 13px; }}
.report-toc, .report-section {{ background: {tokens["section"]}; border: 1px solid {tokens["border"]}; border-radius: 8px; padding: 18px; margin: 18px 0; }}
.report-toc ul {{ margin: 0; padding-left: 20px; }}
.report-toc a {{ color: {tokens["accent"]}; text-decoration: none; }}
.section-text {{ line-height: 1.55; }}
.report-figure {{ margin: 0; }}
.report-figure img {{ display: block; max-width: 100%; height: auto; border: 1px solid {tokens["border"]}; border-radius: 6px; background: #fff; }}
.report-figure figcaption {{ color: {tokens["muted"]}; font-size: 12px; margin-top: 8px; }}
.table-wrap {{ overflow-x: auto; }}
table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
th, td {{ border: 1px solid {tokens["border"]}; padding: 7px 9px; text-align: left; }}
th {{ background: {tokens["border"]}; font-weight: 700; }}
tbody tr:nth-child(even) {{ background: {tokens["table_alt"]}; }}
{custom_css}
</style>
</head>
<body>
<main class="report-container">
<header><h1>{html.escape(title)}</h1><div class="report-meta">Generated by BioNodulo</div></header>
{toc}{section_html}
</main>
</body>
</html>
"""
        output_path = node_output_path(context, self.NODE_ID, "report.html")
        output_path.write_text(document, encoding="utf-8")
        if context is not None and hasattr(context, "register_preview"):
            context.register_preview(output_path, label="HTML Report")
        return {"outputs": {"html_report": str(output_path)}}
