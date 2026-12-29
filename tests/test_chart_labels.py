"""The text of the chart pictures: the names of the table, readable, inside the picture and beside each other."""

from __future__ import annotations

import re
import struct
import unicodedata
import zlib
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple

import pytest

from bionodulo.execution.engine.inputs import with_defaults
from bionodulo.nodes.builtin.visualization_family import bitmap_font as font
from tests.support.builtin_registry import builtin_node_class

NAMES = ["Trp53", "γ-Tub", "Crème"]
LONG = "A_gene_with_a_name_of_forty_letters_Abcd"
MANY = [f"{name}{number}" for number in range(8) for name in ("Trp", "Brca", "γ-Tub", "Crème", "Slc2a")]


class Drawn(NamedTuple):
    text: str
    box: tuple[int, int, int, int]
    size: int
    upwards: bool


@pytest.fixture
def drawn(monkeypatch: pytest.MonkeyPatch) -> list[Drawn]:
    """Every text that reaches a picture, with the place it takes there."""
    texts: list[Drawn] = []
    draw = font.draw_text

    def record(pixels, width, height, x, y, text, color, size, upwards=False):
        if text:
            texts.append(Drawn(text, font.text_box(x, y, text, size, upwards), size, upwards))
        draw(pixels, width, height, x, y, text, color, size, upwards)

    monkeypatch.setattr(font, "draw_text", record)
    return texts


def _table(folder: Path, name: str, lines: list[str]) -> str:
    path = folder / name
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return str(path)


def _bars(folder: Path, names: list[str]) -> dict[str, object]:
    values = [(-1) ** (index % 3 // 2) * (index * 37 % 151 + 10) for index in range(len(names))]
    lines = ["gene\tcount", *(f"{name}\t{value}" for name, value in zip(names, values))]
    return {"table": _table(folder, "bars.tsv", lines), "x_column": "gene", "y_column": "count"}


def _results(folder: Path, names: list[str]) -> dict[str, object]:
    lines = ["gene\tbaseMean\tlog2FoldChange\tpadj"]
    lines += [f"{name}\t{10 + 90 * at}\t{(-1) ** at * (2 + at / 9)}\t1e-{5 + at}" for at, name in enumerate(names)]
    return {"results_table": _table(folder, "results.tsv", lines), "gene_column": "gene"}


def _points(folder: Path, names: list[str]) -> dict[str, object]:
    lines = ["Größe\tµ-Wert\tgene", *(f"{at}\t{at * at - 3}\t{name}" for at, name in enumerate(names))]
    table = _table(folder, "points.tsv", lines)
    return {"table": table, "x_column": "Größe", "y_column": "µ-Wert", "color_column": "gene"}


def _lines(folder: Path, names: list[str]) -> dict[str, object]:
    lines = ["time\t" + "\t".join(names)]
    lines += [f"{at}\t" + "\t".join(str(at * column - 4) for column in range(len(names))) for at in range(5)]
    return {"table": _table(folder, "lines.tsv", lines), "x_column": "time", "y_columns": ",".join(names)}


def _matrix(folder: Path, names: list[str]) -> dict[str, object]:
    lines = ["g\t" + "\t".join(f"{name}_wt" for name in names)]
    lines += [f"{name}\t" + "\t".join(str(row * at % 7) for at in range(len(names))) for row, name in enumerate(names)]
    return {"matrix": _table(folder, "matrix.tsv", lines)}


def _gwas(folder: Path, names: list[str]) -> dict[str, object]:
    lines = ["CHR\tBP\tP\tSNP", *(f"{at % 22 + 1}\t{at * 50 + 1}\t1e-{at % 9 + 2}\t{name}" for at, name in enumerate(names))]
    return {"results_table": _table(folder, "gwas.tsv", lines), "snp_column": "SNP"}


def _studies(folder: Path, names: list[str]) -> dict[str, object]:
    lines = ["study\tlogFC\tci_lower\tci_upper\tshare"]
    lines += [f"{name}\t{at / 9}\t{at / 9 - 0.5}\t{at / 9 + 0.4}\t12.5" for at, name in enumerate(names)]
    return {"table": _table(folder, "studies.tsv", lines), "weight_column": "share"}


def _depth(folder: Path, names: list[str]) -> dict[str, object]:
    lines = [f"{names[0]}\t{at * 10}\t{at * 10 + 10}\t{at % 7 + 1}" for at in range(20)]
    return {"alignment": _table(folder, "depth.bedgraph", lines), "region": f"{names[0]}:1-200", "window_size": 10}


def _tree(folder: Path, names: list[str]) -> dict[str, object]:
    newick = names[0] + ":0.2"
    for at, name in enumerate(names[1:]):
        newick = f"({newick},{name}:0.{at % 8 + 1}){70 + at % 30}:0.1"
    return {"tree_file": _table(folder, "tree.nwk", [newick + ";"])}


def _round_tree(folder: Path, names: list[str]) -> dict[str, object]:
    return {**_tree(folder, names), "layout": "circular"}


def _variants(folder: Path, names: list[str]) -> dict[str, object]:
    lines = ["##fileformat=VCFv4.2", "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO"]
    lines += [f"{name}\t{150 + at}\t.\tA\tG\t{at + 5}\tPASS\t." for at, name in enumerate(names)]
    return {"vcf": _table(folder, "variants.vcf", lines)}


def _chromosomes(folder: Path, names: list[str]) -> dict[str, object]:
    return {"chromosome_sizes": _table(folder, "sizes.bed", [f"{name}\t0\t1000" for name in names])}


def _genes(folder: Path, names: list[str]) -> dict[str, object]:
    step = 900 // len(names)
    lines = [f"chr1\t{at * step + 10}\t{at * step + 10 + step // 2}\t{name}\t0\t+" for at, name in enumerate(names)]
    return {"annotation_track": _table(folder, "genes.bed", lines), "region": "chr1:1-1000"}


#: Every chart of the family that writes text into a PNG, with a table that holds the given names.
CHARTS: dict[str, tuple[str, Callable[[Path, list[str]], dict[str, object]], dict[str, object]]] = {
    "bars": ("bar_chart", _bars, {}),
    "bars-lying": ("bar_chart", _bars, {"orientation": "horizontal"}),
    "volcano": ("volcano_plot", _results, {}),
    "ma": ("ma_plot", _results, {}),
    "scatter": ("scatter_plot", _points, {}),
    "line": ("line_chart", _lines, {}),
    "heatmap": ("heatmap", _matrix, {}),
    "manhattan": ("manhattan_plot", _gwas, {}),
    "forest": ("forest_plot", _studies, {}),
    "coverage": ("coverage_plot", _depth, {}),
    "tree": ("phylo_tree_viewer", _tree, {}),
    "tree-round": ("phylo_tree_viewer", _round_tree, {}),
    "vcf": ("vcf_stats_chart", _variants, {}),
    "circos": ("circos_plot", _chromosomes, {}),
    "igv": ("igv_snapshot", _genes, {}),
}
EVERY_CHART = pytest.mark.parametrize("chart", list(CHARTS))


async def _draw(chart: str, folder: Path, names: list[str], **settings: object) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    node_id, table, fixed = CHARTS[chart]
    node_class = builtin_node_class(node_id)
    # Half the usual dots, which keeps the tests quick and every proportion the same.
    given = {**table(folder, names), **fixed, "dpi": 75, **settings}
    inputs = {**with_defaults({"params": {}}, given, node_class), **given}
    result = await node_class().run(**inputs, context=SimpleNamespace(node_dir=folder))
    return Path(next(iter(result["outputs"].values())))


def _pixels(picture: Path) -> tuple[int, int, bytes]:
    data = picture.read_bytes()
    width, height = struct.unpack(">II", data[16:24])
    start = data.index(b"IDAT")
    length = struct.unpack(">I", data[start - 4 : start])[0]
    rows = zlib.decompress(data[start + 4 : start + 4 + length])
    stride = width * 3 + 1
    return width, height, b"".join(rows[y * stride + 1 : (y + 1) * stride] for y in range(height))


# The letters


def _ink(text: str) -> bytes:
    pixels = bytearray([255, 255, 255]) * (400 * 40)
    font.draw_text(pixels, 400, 40, 5, 10, text, (0, 0, 0), 2)
    return bytes(pixels)


def test_every_letter_has_a_picture_of_its_own() -> None:
    assert _ink("Trp53") != _ink("TRP53")
    letters = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789äöüßéèçñøåαβγδεζηθκλμπστφχψω?"
    size = 20
    seen: dict[tuple[object, ...], str] = {}
    for letter in letters:
        dots = font._ink(letter, size)
        assert dots, letter
        assert dots not in seen, (letter, seen.get(dots))
        seen[dots] = letter


def test_a_letter_without_a_picture_is_written_as_its_code() -> None:
    assert font.readable("Trp53 γ é") == "Trp53 γ é"
    assert font.readable("中") == "[U+4E2D]"
    assert font.readable("a\tb\nc\u200b") == "a b c"
    assert font.readable(unicodedata.normalize("NFD", "Crème")) == "Crème"


def test_a_long_text_is_shortened_to_its_room() -> None:
    assert font.cut("Trp53", 500, 14) == "Trp53"
    short = font.cut(LONG, 120, 14)
    assert short.endswith("…") and LONG.startswith(short[:-1]) and len(short) > 8
    assert font.text_width(short, 14) <= 120
    for room in range(20, 120, 5):
        assert not re.search(r"\[[^\]]*…", font.cut("ab中中", room, 14)), "half a code names another letter"


# The names in the pictures


@EVERY_CHART
@pytest.mark.asyncio
async def test_a_picture_tells_names_apart_that_differ_in_one_letter(chart: str, tmp_path: Path) -> None:
    names = await _draw(chart, tmp_path / "a", ["Trp53", "Brca1"])
    capitals = await _draw(chart, tmp_path / "b", ["TRP53", "Brca1"])
    gamma = await _draw(chart, tmp_path / "c", ["γ-Tub", "Brca1"])
    delta = await _draw(chart, tmp_path / "d", ["δ-Tub", "Brca1"])

    assert names.read_bytes() != capitals.read_bytes()
    assert gamma.read_bytes() != delta.read_bytes()


@EVERY_CHART
@pytest.mark.asyncio
async def test_the_names_of_the_table_are_written(chart: str, tmp_path: Path, drawn: list[Drawn]) -> None:
    await _draw(chart, tmp_path, NAMES, title="Trp53 und γ-Tubulin")

    texts = [item.text for item in drawn]
    assert "Trp53 und γ-Tubulin" in texts
    for name in NAMES[:1] if chart == "coverage" else NAMES:
        assert any(name in text for text in texts), (name, texts)


@pytest.mark.asyncio
async def test_a_round_tree_without_branch_lengths_names_every_tip(tmp_path: Path, drawn: list[Drawn]) -> None:
    tree = _table(tmp_path, "t.nwk", ["((Trp53,γ-Tub)90,(Crème,Brca1),Myc);"])
    await _draw("tree-round", tmp_path, NAMES, tree_file=tree)

    assert {"Trp53", "γ-Tub", "Crème", "Brca1", "Myc"} <= {item.text for item in drawn}


AXES = {
    "bars": ("gene", "count"),
    "bars-lying": ("count", "gene"),
    "volcano": ("log2 fold change", "-log10(p-value)"),
    "ma": ("mean expression (log10)", "log2 fold change"),
    "scatter": ("Größe", "µ-Wert"),
    "line": ("time", "Level γ"),
    "manhattan": ("Chromosome", "-log10(p-value)"),
    "coverage": ("Trp53 position", "Coverage"),
}


@pytest.mark.parametrize("chart", list(AXES))
@pytest.mark.asyncio
async def test_each_axis_carries_its_own_name(chart: str, tmp_path: Path, drawn: list[Drawn]) -> None:
    settings = {"ylabel": "Level γ"} if chart == "line" else {}
    picture = await _draw(chart, tmp_path, NAMES, **settings)

    width, height, _ = _pixels(picture)
    below, beside = AXES[chart]
    (under,) = [item for item in drawn if item.text == below and not item.upwards]
    (left,) = [item for item in drawn if item.text == beside and item.upwards]
    assert under.box[1] > height * 0.85
    assert abs((under.box[0] + under.box[2]) / 2 - width / 2) < width * 0.2
    assert left.box[2] < width * 0.05
    assert abs((left.box[1] + left.box[3]) / 2 - height / 2) < height * 0.1


@EVERY_CHART
@pytest.mark.parametrize(
    ("names", "settings"),
    [
        (NAMES, {}),
        ([*NAMES, LONG, LONG[::-1]], {}),
        (MANY, {}),
        (MANY, {"width": 9.6, "height": 5.4, "dpi": 100}),
        ([*NAMES, LONG], {"width": 3.2, "height": 2.4, "dpi": 100}),
    ],
    ids=["three", "long", "forty", "forty-960", "tiny"],
)
@pytest.mark.asyncio
async def test_text_can_be_read_and_covers_no_other(
    chart: str, names: list[str], settings: dict[str, object], tmp_path: Path, drawn: list[Drawn]
) -> None:
    if chart == "igv":
        settings = {key: value for key, value in settings.items() if key != "height"}
    picture = await _draw(chart, tmp_path, names, **settings)

    width, height, _ = _pixels(picture)
    assert len(drawn) > 3
    for item in drawn:
        x0, y0, x1, y1 = item.box
        assert 0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height, item
        assert item.size >= font.SMALLEST, item
    for index, one in enumerate(drawn):
        for other in drawn[index + 1 :]:
            apart = (
                one.box[2] <= other.box[0]
                or other.box[2] <= one.box[0]
                or one.box[3] <= other.box[1]
                or other.box[3] <= one.box[1]
            )
            assert apart, (one, other)


@EVERY_CHART
@pytest.mark.asyncio
async def test_names_have_a_size_one_can_read_when_the_picture_is_960_wide(
    chart: str, tmp_path: Path, drawn: list[Drawn]
) -> None:
    picture = await _draw(chart, tmp_path, NAMES)

    width, _, _ = _pixels(picture)
    for item in drawn:
        if any(name in item.text for name in NAMES):
            assert item.size * 960 / width >= 11.5, item


@pytest.mark.asyncio
async def test_forty_bars_all_carry_their_name(tmp_path: Path, drawn: list[Drawn]) -> None:
    await _draw("bars", tmp_path / "up", MANY, dpi=150)
    assert set(MANY) <= {item.text for item in drawn if item.upwards}

    drawn.clear()
    await _draw("bars-lying", tmp_path / "lying", MANY, dpi=150)
    assert set(MANY) <= {item.text for item in drawn if not item.upwards}


@pytest.mark.parametrize("chart", ["bars", "bars-lying"])
@pytest.mark.asyncio
async def test_the_bars_keep_the_scale_of_their_values(chart: str, tmp_path: Path) -> None:
    folder = tmp_path / "in"
    folder.mkdir()
    table = _table(folder, "t.tsv", ["gene\tcount", "Trp53\t10", f"{LONG}\t150", "γ-Tub\t-60"])
    picture = await _draw(chart, tmp_path, NAMES, table=table, color="#2563EB", show_values=False)

    width, height, pixels = _pixels(picture)
    bar = bytes((0x25, 0x63, 0xEB))
    lying = chart == "bars-lying"
    lines = (
        [pixels[y * width * 3 : (y + 1) * width * 3] for y in range(height)]
        if lying
        else [b"".join(pixels[(y * width + x) * 3 :][:3] for y in range(height)) for x in range(width)]
    )
    lengths: list[int] = []
    for line in lines:
        length = sum(line[at : at + 3] == bar for at in range(0, len(line), 3))
        if length and (not lengths or abs(length - lengths[-1]) > 2):
            lengths.append(length)
    # Both ends of a bar are drawn, so it has one dot more than its length.
    ten, hundred_and_fifty, minus_sixty = (length - 1 for length in lengths)
    assert hundred_and_fifty / ten == pytest.approx(15, rel=0.05)
    assert hundred_and_fifty / minus_sixty == pytest.approx(2.5, rel=0.02)


@pytest.mark.asyncio
async def test_the_key_of_grouped_bars_stands_beside_the_plot(tmp_path: Path, drawn: list[Drawn]) -> None:
    rows = [f"{name}\t{at + 5}\t{group}" for at, name in enumerate(NAMES) for group in ("Wild type", "Trp53-ko")]
    table = _table(tmp_path, "g.tsv", ["gene\tcount\tgroup", *rows])
    picture = await _draw("bars", tmp_path, NAMES, table=table, group_column="group", color="#2563EB")

    width, height, pixels = _pixels(picture)
    keys = [item for item in drawn if item.text in {"Wild type", "Trp53-ko"}]
    assert len(keys) == 2
    middle = pixels[(height * 3 // 4) * width * 3 :][: width * 3]
    bare_from = max(at // 3 for at in range(0, width * 3, 3) if middle[at : at + 3] != b"\xff\xff\xff")
    assert all(item.box[0] > bare_from for item in keys)


# The other formats of Bar Chart


@pytest.mark.parametrize(("chart", "below", "beside"), [("bars", "gene", "count"), ("bars-lying", "count", "gene")])
@pytest.mark.asyncio
async def test_bar_chart_svg_and_html_name_both_axes(chart: str, below: str, beside: str, tmp_path: Path) -> None:
    svg = (await _draw(chart, tmp_path / "svg", NAMES, format="svg")).read_text(encoding="utf-8")
    names = re.findall(r'<text class="axis-name"([^>]*)>([^<]+)<', svg)
    assert [("rotate" in place, name) for place, name in names] == [(False, below), (True, beside)]

    page = (await _draw(chart, tmp_path / "html", NAMES, format="html")).read_text(encoding="utf-8")
    assert re.search(rf'"xaxis": \{{"title": "{below}"', page)
    assert re.search(rf'"yaxis": \{{"title": "{beside}"', page)


@pytest.mark.asyncio
async def test_bar_chart_svg_turns_names_that_are_wider_than_their_bars(tmp_path: Path) -> None:
    few = (await _draw("bars", tmp_path / "few", NAMES, format="svg")).read_text(encoding="utf-8")
    many = (await _draw("bars", tmp_path / "many", MANY, format="svg")).read_text(encoding="utf-8")

    labels = r'<text class="bar-category-label"([^>]*)>([^<]+)<title>([^<]+)<'
    assert [(text, "rotate" in place) for place, text, _ in re.findall(labels, few)] == [(n, False) for n in NAMES]
    assert [(text, "rotate" in place) for place, text, _ in re.findall(labels, many)] == [(n, True) for n in MANY]
