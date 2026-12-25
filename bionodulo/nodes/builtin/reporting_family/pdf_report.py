"""Small multi-page PDF 1.4 reporting contract."""

from __future__ import annotations

import csv
import re
import textwrap
from pathlib import Path
from typing import Any

from .adapter import ReportingNode, node_output_path, read_table_rows, section_names
from .html_report import _input_files, _refusal, _shorten, _shown_path


PDF_REFERENCE_URL = "https://opensource.adobe.com/dc-acrobat-sdk-docs/pdfstandards/pdfreference1.4.pdf"
FONT_SIZE = 11
MAX_TABLE_ROWS = 50
# Adobe's Helvetica.afm: the width, in thousandths of the font size, of every
# character of WinAnsiEncoding that is not 556 wide, as "?" and the digits are.
_HELVETICA_WIDTHS = {
    char: width
    for width, chars in (
        (191, "'"),
        (222, "ijl\u201a\u2018\u2019"),
        (260, "|\xa6"),
        (278, " !,./:;I[\\]ft\xa0\xb7\xcc\xcd\xce\xcf\xec\xed\xee\xef"),
        (333, "()-`r\u201e\u02c6\u2039\u201c\u201d\u02dc\u203a\xa1\xa8\xad\xaf\xb2\xb3\xb4\xb8\xb9"),
        (334, "{}"),
        (350, "\u2022"),
        (355, '"'),
        (365, "\xba"),
        (370, "\xaa"),
        (389, "*"),
        (400, "\xb0"),
        (469, "^"),
        (500, "Jcksvxyz\u0161\u017e\xe7\xfd\xff"),
        (537, "\xb6"),
        (584, "+<=>~\xac\xb1\xd7\xf7"),
        (611, "FTZ\u017d\xbf\xdf\xf8"),
        (667, "&ABEKPSVXY\u0160\u0178\xc0\xc1\xc2\xc3\xc4\xc5\xc8\xc9\xca\xcb\xdd\xde"),
        (722, "CDHNRUw\xc7\xd0\xd1\xd9\xda\xdb\xdc"),
        (737, "\xa9\xae"),
        (778, "GOQ\xd2\xd3\xd4\xd5\xd6\xd8"),
        (833, "Mm"),
        (834, "\xbc\xbd\xbe"),
        (889, "%\xe6"),
        (944, "W\u0153"),
        (1000, "\u2026\u2030\u0152\u2014\u2122\xc6"),
        (1015, "@"),
    )
    for char in chars
}


def _pdf_escape(value: Any) -> str:
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace("(", "\\(")
        .replace(")", "\\)")
        .replace("\r", " ")
        .replace("\n", " ")
    )


def _line_width(line: str) -> float:
    """The points *line* takes on the page."""
    return sum(_HELVETICA_WIDTHS.get(char, 556) for char in line.rstrip()) * FONT_SIZE / 1000


def _wrapped_lines(lines: list[str], *, max_chars: int, max_width: float) -> list[str]:
    wrapped: list[str] = []
    for line in lines:
        expanded = str(line).expandtabs(4)
        if not expanded:
            wrapped.append("")
            continue
        chars = max_chars
        while True:
            pieces = textwrap.wrap(
                expanded,
                width=chars,
                replace_whitespace=False,
                drop_whitespace=False,
                break_long_words=True,
                break_on_hyphens=False,
            ) or [""]
            widest = max(map(_line_width, pieces))
            if widest <= max_width or chars == 1:
                break
            # Capitals and sequences are wider than the character count assumes.
            chars = max(1, min(chars - 1, int(chars * max_width / widest)))
        wrapped.extend(pieces)
    return wrapped


def _page_stream(lines: list[str], *, page_height: int, margin: int = 56) -> bytes:
    parts = ["BT", f"/F1 {FONT_SIZE} Tf", "14 TL", f"1 0 0 1 {margin} {page_height - margin} Tm"]
    for index, line in enumerate(lines):
        if index:
            parts.append("T*")
        parts.append(f"({_pdf_escape(line)}) Tj")
    parts.append("ET")
    # cp1252 is the byte for byte counterpart of the font's WinAnsiEncoding.
    return ("\n".join(parts) + "\n").encode("cp1252", errors="replace")


def write_pdf14(
    path: Path,
    *,
    lines: list[str],
    title: str,
    author: str,
    page_size: str,
    orientation: str,
) -> None:
    sizes = {"a4": (595, 842), "letter": (612, 792)}
    if page_size not in sizes:
        raise ValueError(f"Unsupported PDF page size: {page_size}")
    if orientation not in {"portrait", "landscape"}:
        raise ValueError(f"Unsupported PDF orientation: {orientation}")
    width, height = sizes[page_size]
    if orientation == "landscape":
        width, height = height, width

    margin = 56
    max_chars = max(20, int((width - 2 * margin) / 6.1))
    lines_per_page = max(1, int((height - 2 * margin) / 14))
    wrapped = _wrapped_lines(lines, max_chars=max_chars, max_width=width - 2 * margin)
    pages = [wrapped[index : index + lines_per_page] for index in range(0, len(wrapped), lines_per_page)]
    if not pages:
        pages = [[]]

    page_ids = [4 + index * 2 for index in range(len(pages))]
    content_ids = [page_id + 1 for page_id in page_ids]
    info_id = 4 + len(pages) * 2
    objects: list[bytes | None] = [None] * (info_id + 1)
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode("ascii")
    objects[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    for page_id, content_id, page_lines in zip(page_ids, content_ids, pages, strict=True):
        objects[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
        ).encode("ascii")
        stream = _page_stream(page_lines, page_height=height, margin=margin)
        objects[content_id] = (
            f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"endstream"
        )
    objects[info_id] = (
        f"<< /Title ({_pdf_escape(title)}) /Author ({_pdf_escape(author)}) /Producer (BioNodulo) >>"
    ).encode("latin-1", errors="replace")

    chunks = [b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"]
    offsets = [0] * (info_id + 1)
    for object_id in range(1, info_id + 1):
        offsets[object_id] = sum(map(len, chunks))
        payload = objects[object_id]
        assert payload is not None
        chunks.append(f"{object_id} 0 obj\n".encode("ascii") + payload + b"\nendobj\n")
    xref_offset = sum(map(len, chunks))
    chunks.append(f"xref\n0 {info_id + 1}\n".encode("ascii"))
    chunks.append(b"0000000000 65535 f \n")
    chunks.extend(f"{offsets[index]:010d} 00000 n \n".encode("ascii") for index in range(1, info_id + 1))
    chunks.append(
        (
            f"trailer\n<< /Size {info_id + 1} /Root 1 0 R /Info {info_id} 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    path.write_bytes(b"".join(chunks))


def _own_name(name: str) -> str:
    """*name* without the folders of a path written on Windows, whose separator is a letter elsewhere."""
    return re.split(r"[\\/]", name)[-1] or name


def _named(path: Path, context: Any) -> tuple[str, str]:
    """How the report names *path*, and the heading its section gets when the person gave none.

    The dots of a name that is cut are written as three.
    """
    name = _own_name(path.name)
    own = path if name == path.name else path.with_name(name)
    shown = _shown_path(own, context)
    return shown.replace("\u2026", "..."), (_shorten(own.stem) or shown).replace("\u2026", "...")


def _picture_lines(path: Path, shown: str) -> list[str]:
    refusal = _refusal(path, "picture")
    if refusal is not None:
        return [f"{shown} {refusal}"]
    return [f"Image: {shown}", "The PDF does not show pictures. Open it from the step that wrote it."]


def _table_lines(path: Path, shown: str) -> list[str]:
    refusal = _refusal(path, "table")
    if refusal is not None:
        return [f"{shown} {refusal}"]
    try:
        header, body = read_table_rows(path, max_body_rows=MAX_TABLE_ROWS + 1)
    except csv.Error:
        return [f"{shown} could not be read as a table. Open it from the step that wrote it."]
    rows = ([header] if header else []) + body[:MAX_TABLE_ROWS]
    cut = [f"Only the first {MAX_TABLE_ROWS} rows are shown."] if len(body) > MAX_TABLE_ROWS else []
    return [*(" | ".join(row) for row in rows), *cut, f"File: {shown}"]


class PDFReportNode(ReportingNode):
    """Generate a wrapped, multi-page PDF 1.4 text and table report."""

    NODE_ID = "pdf_report"
    DISPLAY_NAME = "PDF Report"
    DESCRIPTION = "Generate printable multi-page PDF reports with text and table summaries."
    SEARCH_ALIASES = ["pdf report", "pdf", "printable report", "publication", "document", "static report"]
    RETURN_TYPES = ("PDF_REPORT",)
    RETURN_NAMES = ("pdf_report",)
    OUTPUT_NODE = True
    VERSION = "1.4"
    CACHE_VERSION = "1.4-winansi"
    DOCUMENTATION_URL = PDF_REFERENCE_URL
    UPSTREAM_SOURCE = "PDF Reference, Third Edition, version 1.4; BioNodulo native reporting baseline"
    PDF_SPEC_VERSION = "1.4"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {"title": ("STRING", {"default": "BioNodulo Report"})},
            "optional": {
                "images": (
                    "FILE",
                    {
                        "default": "",
                        "multiple": True,
                        "description": "Image files to list, from one or more links or as comma-separated text",
                    },
                ),
                "tables": (
                    "FILE",
                    {
                        "default": "",
                        "multiple": True,
                        "description": (
                            "CSV/TSV tables to include, from one or more links or as comma-separated text. "
                            f"Each table shows its first {MAX_TABLE_ROWS} rows."
                        ),
                    },
                ),
                "text": ("STRING", {"default": "", "multiline": True}),
                "section_names": ("STRING", {"default": ""}),
                "page_size": ("STRING", {"default": "A4", "options": ["A4", "Letter"]}),
                "orientation": ("STRING", {"default": "portrait", "options": ["portrait", "landscape"]}),
                "author": ("STRING", {"default": "BioNodulo"}),
                "header_text": ("STRING", {"default": ""}),
            },
            "hidden": {},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        validation = super().VALIDATE_INPUTS(inputs)
        if validation is not True:
            return validation
        page_size = str(inputs.get("page_size", "A4") or "A4").strip().lower()
        if page_size not in {"a4", "letter"}:
            return f"Unsupported PDF page size: {inputs.get('page_size')}"
        orientation = str(inputs.get("orientation", "portrait") or "portrait").strip().lower()
        if orientation not in {"portrait", "landscape"}:
            return f"Unsupported PDF orientation: {orientation}"
        return True

    async def run(self, **kwargs: Any) -> dict[str, Any]:
        context = kwargs.pop("context", None)
        validation = self.VALIDATE_INPUTS(kwargs)
        if validation is not True:
            raise ValueError(str(validation))
        title = str(kwargs.get("title", "BioNodulo Report") or "BioNodulo Report")
        author = str(kwargs.get("author", "BioNodulo") or "BioNodulo")
        page_size = str(kwargs.get("page_size", "A4") or "A4").strip().lower()
        orientation = str(kwargs.get("orientation", "portrait") or "portrait").strip().lower()
        images = _input_files(kwargs.get("images", ""))
        tables = _input_files(kwargs.get("tables", ""))
        names = section_names(kwargs.get("section_names", ""))

        lines = [title, f"Generated by {author}"]
        header = str(kwargs.get("header_text", "") or "").strip()
        if header:
            lines.append(header)
        lines.append("")
        text = str(kwargs.get("text", "") or "").strip()
        if text:
            for section in text.split("\n---\n"):
                lines.extend(line.strip() for line in section.strip().splitlines() if line.strip())
                lines.append("")
        # A name belongs to a place in the list of linked files, pictures first.
        for index, path in enumerate([*images, *tables]):
            if path is None:
                continue
            shown, heading = _named(path, context)
            body = _picture_lines(path, shown) if index < len(images) else _table_lines(path, shown)
            lines.extend([names[index] if index < len(names) else heading, *body, ""])

        output_path = node_output_path(context, self.NODE_ID, "report.pdf")
        write_pdf14(
            output_path,
            lines=lines,
            title=title,
            author=author,
            page_size=page_size,
            orientation=orientation,
        )
        if context is not None and hasattr(context, "register_preview"):
            context.register_preview(output_path, label="PDF Report")
        return {"outputs": {"pdf_report": str(output_path)}}
