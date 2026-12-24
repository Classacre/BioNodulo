"""The configuration files of the Circos and Circos table viewer nodes.

The Galaxy wrapper has no such files: it writes them for each job from the job's
settings. These are its templates (tools-iuc ``tools/circos``:
``macros_conffiles.xml``, ``circos.xml`` and ``tableviewer.xml``) filled in from
the inputs of the node, with the wrapper's own value for every setting the node
has no input for.
"""

from __future__ import annotations

import re
from typing import Any

UNIT_BASES = {"bases": 1, "kb": 1000, "mb": 1_000_000, "gb": 1_000_000_000}
UNIT_MULTIPLIERS = {"bases": "1", "kb": "1e-3", "mb": "1e-6", "gb": "1e-9"}
HEX_COLOUR = re.compile(r"#[0-9A-Fa-f]{6}")


def rgb(colour: str) -> str:
    """``#RRGGBB`` as Circos writes a colour: ``r, g, b``."""
    return ", ".join(str(int(colour[start : start + 2], 16)) for start in (1, 3, 5))


def chromosome_text(value: Any) -> str:
    """A chromosome list without spaces, as Circos reads it."""
    return re.sub(r"\s", "", str(value or ""))


def _setting(inputs: dict[str, Any], name: str, default: int | float) -> float:
    value = inputs.get(name)
    return float(default if value is None or str(value) == "" else value)


def _yes(inputs: dict[str, Any], name: str, default: bool) -> str:
    return "yes" if inputs.get(name, default) else "no"


def _limits(inputs: dict[str, Any], defaults: dict[str, int]) -> list[str]:
    return [f"{name}* = {int(_setting(inputs, name, default))}" for name, default in defaults.items()]


def _lines(*lines: str) -> str:
    return "\n".join(lines) + "\n"


def _rings(count: int) -> list[tuple[float, float]]:
    """Outer and inner radius of each 2D track: the wrapper's ring first, each further one inside it."""
    step = min(0.10, 0.70 / max(1, count))
    return [(0.89 - index * step, 0.89 - index * step - step * 0.9) for index in range(count)]


def circos_files(
    inputs: dict[str, Any],
    *,
    limits: dict[str, int],
    data_tracks: int,
    link_tracks: int,
    png: bool,
    svg: bool,
) -> dict[str, str]:
    """The five files of ``circos/conf`` for one run."""
    units = str(inputs.get("units", "mb") or "mb")
    chosen = chromosome_text(inputs.get("limit_chromosomes"))
    reversed_ones = chromosome_text(inputs.get("chromosomes_reverse"))

    main = [
        "<<include colors_fonts_patterns.conf>>",
        "<<include housekeeping.conf>>",
        *_limits(inputs, limits),
        "<colors>",
        "<<include karyotype-colors.conf>>",
        "</colors>",
        "karyotype = karyotype.txt",
        f"chromosomes_units = {UNIT_BASES[units]}",
    ]
    if chosen:
        order = dict.fromkeys(part.split(":", 1)[0] for part in re.split("[;,]", chosen) if part)
        main += [
            f"chromosomes = {chosen}",
            f"chromosomes_order = {','.join(order)}",
            "chromosomes_display_default = no",
        ]
    if reversed_ones:
        main.append(f"chromosomes_reverse = {reversed_ones}")
    main += ["<image>", "dir = .", "file = circos.png"]
    if png:
        main.append("png = yes")
    if svg:
        main.append("svg = yes")
    main += [
        f"angle_offset = {int(_setting(inputs, 'angle_offset', -90))}",
        "angle_orientation = clockwise",
        "auto_alpha_colors = yes",
        "auto_alpha_steps = 5",
        f"background = {rgb('#ffffff')}",
        f"radius* = {int(_setting(inputs, 'image_radius', 1500))}p",
        "</image>",
        "<zooms>",
        "</zooms>",
        "<<include ticks.conf>>",
        "<<include ideogram.conf>>",
        "<<include data.conf>>",
        "<<include links.conf>>",
    ]

    ticks = [
        "show_ticks = yes",
        "show_tick_labels = yes",
        "<ticks>",
        "radius = 1r",
        "color = black",
        "skip_first_label = no",
        "skip_last_label = no",
        "thickness = 2p",
        f"multiplier = {UNIT_MULTIPLIERS[units]}",
        "</ticks>",
    ]

    ideogram = [
        "<ideogram>",
        "<spacing>",
        "default = 0.5u",
        "</spacing>",
        f"radius = {_setting(inputs, 'ideogram_radius', 0.9):g}r",
        f"thickness = {_setting(inputs, 'ideogram_thickness', 30):g}p",
        "fill = yes",
        "show_label = yes",
        "label_radius = dims(ideogram,radius) + 0.075r",
        "label_size = 24",
        "label_parallel = yes",
        "show_bands = yes",
        "fill_bands = yes",
        "band_transparency = 3",
        f"band_stroke_color = {rgb('#000000')}",
        "band_stroke_thickness = 0",
        "</ideogram>",
    ]

    rings = _rings(data_tracks)
    data = ["<plots>"]
    for index, (outer, inner) in enumerate(rings):
        data += [
            "<plot>",
            f"file = data/data-{index}.txt",
            f"r1 = {outer:.4g}r",
            f"r0 = {inner:.4g}r",
            "z = 0",
            "orientation = out",
            "minsize = 0u",
            "type = histogram",
            "extend_bin = no",
            "fill_color = 255, 220, 252, 1.0",
            "fill_under = yes",
            "color = 0, 0, 0, 1.0",
            "thickness = 1",
            "<rules>",
            "</rules>",
            "<axes>",
            "</axes>",
            "<backgrounds>",
            "</backgrounds>",
            "</plot>",
        ]
    data.append("</plots>")

    # The wrapper's 0.8, moved inwards when the 2D tracks reach further in than that.
    link_radius = min(0.8, rings[-1][1]) if len(rings) > 1 else 0.8
    links = ["<links>"]
    for index in range(link_tracks):
        links += [
            "<link>",
            f"file = data/links-{index}.txt",
            f"radius = {link_radius:.4g}r",
            "z = 0",
            "ribbon = yes",
            "minsize = 0u",
            "color = 0, 0, 0, 1.0",
            "bezier_radius = 0.1r",
            "thickness = 15",
            "crest = 0.5",
            "bezier_radius_purity = 0.75",
            "<rules>",
            "</rules>",
            "</link>",
        ]
    links.append("</links>")

    return {
        "circos.conf": _lines(*main),
        "ticks.conf": _lines(*ticks),
        "ideogram.conf": _lines(*ideogram),
        "data.conf": _lines(*data),
        "links.conf": _lines(*links),
    }


# tableviewer.xml, configfile parse_table_conf, without its comments.
TABLEVIEWER_PARSE_TABLE_CONF = """\
max_col_num = 200
max_row_num = 200
skip_rows = 0
header = yes
col_order_row = no
use_col_order_row = no
col_size_row = no
use_col_size_row = no
col_color_row = no
use_col_color_row = no
row_order_col = no
use_row_order_col = no
row_size_col = no
use_row_size_col = no
row_color_col = no
use_row_color_col = no
segment_order = size_desc
segment_color_order = ascii
use_segment_normalization = no
segment_normalization_function = 1000
segment_normalization_scheme = value
placement_order = row,col
ribbon_bundle_order = size_desc
reverse_rows = no
reverse_columns = no
intra_cell_handling = show
ribbon_layer_order = size_asc
ribbon_variable = no
ribbon_variable_intra_collapse = yes
use_cell_remap = no
cell_remap_formula = round(10*X)
use_scaling = no
scaling_type = atten_large
scale_factor = 1
blank_means_missing = no
missing_cell_value = -
cutoff_cell_handling = hide
<linkcolor>
color_source = row
percentile_source = larger
color_transparency = 1
color_remap = no
color_autoremap = no
<percentile 50>
color = dgrey
transparency = 5
</percentile>
<percentile 60>
transparency = 5
</percentile>
<percentile 70>
transparency = 4
</percentile>
<percentile 80>
transparency = 3
</percentile>
<percentile 90>
transparency = 2
stroke_color = black
stroke_thickness = 1p
</percentile>
<percentile 100>
transparency = 1
stroke_color = black
stroke_thickness = 3p
</percentile>
</linkcolor>
<linkparam>
color = vdgrey
</linkparam>
percentile_sampling = 5
percentile_method = count
percentile_unique_only = yes
percentile_data_domain = raw
<colors>
h0 = 0
s0 = 1
v0 = 1
h1 = 300
s1 = 1
v1 = 1
</colors>
data_mult = 1
segment_label_size_progression = 4
segment_label_uppercase = no
<segment_colors>
interpolate_type = size
h0 = 0
s0 = 0.8
v0 = 0.9
h1 = 300
s1 = 0.8
v1 = 0.9
</segment_colors>
shorten_text = no
<string_replace>
chromosome = chr
</string_replace>
strict_sanity = yes
color_prefix = color
field_delim = \\s
field_delim_collapse = yes
strip_leading_space = yes
remove_cell_rx = "',
"""


def tableviewer_conf(inputs: dict[str, Any], *, limits: dict[str, int]) -> str:
    """``circos/etc/circos.conf`` of one table viewer run (tableviewer.xml, configfile circos_conf)."""
    segment_colour = rgb(str(inputs.get("segment_color") or "#000000"))
    tick_colour = rgb(str(inputs.get("tick_color") or "#000000"))
    highlights = []
    for show, name, inner, outer in (
        (True, "row", "1r+300p", "1r+310p"),
        (True, "col", "1r+320p", "1r+330p"),
        (True, "all", "1r+260p", "1r+280p"),
        (False, "cap.col", "0.999r-30p", "0.999r-10p"),
        (False, "cap.row", "0.999r-20p", "0.999r"),
    ):
        highlights += ["<highlight>", *(["show = yes"] if show else [])]
        highlights += [f"file = data/{name}.txt", f"r0 = {inner}", f"r1 = {outer}", "</highlight>"]

    return _lines(
        "<colors>",
        "<<include data/colors.conf>>",
        "<<include data/colors_percentile.conf>>",
        "</colors>",
        "<ideogram>",
        "<spacing>",
        "default = 0.010r",
        "</spacing>",
        "thickness        = 25p",
        "stroke_thickness = 2",
        "stroke_color     = vdgrey",
        "fill             = yes",
        f"fill_color       = {segment_colour}",
        "radius         = 0.70r",
        f"show_label     = {_yes(inputs, 'segment_show_label', True)}",
        f"label_font     = {inputs.get('segment_font', 'bold') or 'bold'}",
        "label_radius   = dims(image,radius) - 50p",
        f"label_size     = {int(_setting(inputs, 'segment_label_size', 50))}",
        f"label_parallel = {_yes(inputs, 'segment_parallel', False)}",
        "show_bands     = no",
        "</ideogram>",
        "show_ticks          = yes",
        f"show_tick_labels    = {_yes(inputs, 'tick_show_label', True)}",
        "<ticks>",
        "skip_first_label = no",
        "skip_last_label  = no",
        "radius           = dims(ideogram,radius_outer)",
        "size             = 12p",
        f"label_font       = {inputs.get('tick_font', 'normal') or 'normal'}",
        f"label_size       = {int(_setting(inputs, 'tick_label_size', 24))}",
        "label_offset     = 5p",
        "format           = %d",
        f"color            = {tick_colour}",
        "thickness        = 2p",
        "<tick>",
        "spacing_type   = relative",
        "rspacing       = 0.1",
        "show_label     = yes",
        "label_relative = yes",
        "label_size     = 20p",
        "suffix         = %",
        "rmultiplier    = 100",
        "offset         = 100p",
        "</tick>",
        "<tick>",
        "spacing_type   = relative",
        "rspacing       = 0.02",
        "show_label     = no",
        "offset         = 100p",
        "</tick>",
        "<tick>",
        "spacing        = 10u",
        "show_label     = yes",
        "</tick>",
        "<tick>",
        "spacing        = 1u",
        "show_label     = no",
        "</tick>",
        "</ticks>",
        "karyotype = data/karyotype.txt",
        "<image>",
        "<<include etc/image.conf>>",
        "</image>",
        "chromosomes_units              = 10",
        "chromosomes_display_default    = yes",
        "chromosomes_order_by_karyotype = yes",
        "<highlights>",
        "stroke_color     = vdgrey",
        "stroke_thickness = 1",
        *highlights,
        "</highlights>",
        "<links>",
        "<link>",
        "ribbon           = yes",
        "flat             = yes",
        "file             = data/cells.txt",
        "bezier_radius    = 0.0r",
        "radius           = 0.999r-30p",
        "thickness        = 1",
        "color            = grey",
        "stroke_color     = dgrey",
        "stroke_thickness = 1",
        "<rules>",
        "<rule>",
        "condition  = 1",
        "radius1    = 0.999r-20p",
        "</rule>",
        "</rules>",
        "</link>",
        "</links>",
        "<<include etc/colors_fonts_patterns.conf>>",
        "<<include etc/housekeeping.conf>>",
        *_limits(inputs, limits),
    )
