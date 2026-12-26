// One colour per data type, shared by the links on the canvas and the ports
// they leave and enter, so a FASTQ link and both of its ends read alike.
// Sequencing reads lean warm, alignment formats blue, variants red,
// quantification purple and scalars desaturated jewel tones; any other type
// gets a stable colour from its name, the same for everyone sharing a workflow.

/** The colour of a port that takes anything (ANY, '*') or has no declared type. */
export const NEUTRAL_TYPE_COLOR = '#94a3b8';

const TYPE_COLORS: Record<string, string> = {
  FASTQ: '#f59e0b', FASTQ_LIST: '#f59e0b', FASTQ_PAIRED: '#f59e0b',
  FASTA: '#8b5cf6', FASTA_LIST: '#8b5cf6', BIOSEQ: '#8b5cf6', BIOSEQ_LIST: '#8b5cf6',
  BAM: '#3b82f6', BAM_INDEXED: '#2563eb', SAM: '#60a5fa', CRAM: '#1d4ed8',
  VCF: '#ef4444', VCF_INDEXED: '#dc2626', BCF: '#f43f5e',
  GFF: '#10b981', GTF: '#10b981', BED: '#22c55e', BEDGRAPH: '#84cc16', BIGWIG: '#65a30d',
  ASSEMBLY: '#22c55e', ASSEMBLY_DIR: '#16a34a',
  PHYLOGENY_TREE: '#14b8a6', NEWICK: '#14b8a6', MSA: '#0d9488',
  INDEX_DIR: '#06b6d4', KRAKEN2_DB: '#0891b2',
  BWA_INDEX: '#06b6d4', HISAT2_INDEX: '#06b6d4', BOWTIE2_INDEX: '#06b6d4',
  KALLISTO_INDEX: '#06b6d4', SALMON_INDEX: '#06b6d4',
  QC_REPORT_DIR: '#ec4899', MULTIQC_REPORT: '#ec4899',
  HTML_REPORT: '#f97316', PDF: '#f97316', PNG: '#fb7185', IMAGE: '#fb7185',
  CSV: '#a855f7', TSV: '#a855f7', COUNT_MATRIX: '#a855f7', SAMPLE_SHEET: '#a855f7',
  DIRECTORY: '#64748b', OUTPUT_DIR: '#475569', FILE: '#94a3b8',
  // STRING ports are on most nodes, so their mid slate keeps a 3:1 contrast on
  // the light and the dark node surface alike; a dark slate vanishes on the latter.
  STRING: '#7a8aa6', INT: '#6366f1', FLOAT: '#f43f5e', BOOLEAN: '#eab308',
};

const FALLBACK_PALETTE = [
  '#94a3b8', '#a78bfa', '#fb923c', '#34d399', '#fbbf24',
  '#f472b6', '#60a5fa', '#a3e635', '#22d3ee', '#fda4af',
];

function hashString(value: string): number {
  let hash = 5381;
  for (let i = 0; i < value.length; i += 1) {
    hash = ((hash << 5) + hash + value.charCodeAt(i)) | 0;
  }
  return Math.abs(hash);
}

/**
 * The colour of a data type. A union ('BAM,SAM' or 'BAM|SAM') takes the
 * colour of its first member; ANY, '*' and an empty type are neutral grey.
 */
export function typeColor(type: string | null | undefined): string {
  const first = String(type ?? '').split(/[|,]/)[0].trim().toUpperCase();
  if (!first || first === 'ANY' || first === '*') return NEUTRAL_TYPE_COLOR;
  return TYPE_COLORS[first] ?? FALLBACK_PALETTE[hashString(first) % FALLBACK_PALETTE.length];
}

/** Every colour typeColor gives, for checks over all of them. */
export const ALL_TYPE_COLORS: readonly string[] = [...new Set([NEUTRAL_TYPE_COLOR, ...Object.values(TYPE_COLORS), ...FALLBACK_PALETTE])];

/**
 * The dark text on a light colour. Darker than the theme's text: the
 * mid-light violets and indigos of the node categories reach 4.5:1 only with
 * a near-black on them, and white does not reach it there either.
 */
export const DARK_TEXT_ON_COLOR = '#020617';

type Rgb = [number, number, number];

// The CSS named colours, as name and #rrggbb digits.
const NAMED_COLORS = new Map(('aliceblue:f0f8ff antiquewhite:faebd7 aqua:00ffff aquamarine:7fffd4 azure:f0ffff beige:f5f5dc '
  + 'bisque:ffe4c4 black:000000 blanchedalmond:ffebcd blue:0000ff blueviolet:8a2be2 brown:a52a2a burlywood:deb887 '
  + 'cadetblue:5f9ea0 chartreuse:7fff00 chocolate:d2691e coral:ff7f50 cornflowerblue:6495ed cornsilk:fff8dc crimson:dc143c '
  + 'cyan:00ffff darkblue:00008b darkcyan:008b8b darkgoldenrod:b8860b darkgray:a9a9a9 darkgreen:006400 darkgrey:a9a9a9 '
  + 'darkkhaki:bdb76b darkmagenta:8b008b darkolivegreen:556b2f darkorange:ff8c00 darkorchid:9932cc darkred:8b0000 '
  + 'darksalmon:e9967a darkseagreen:8fbc8f darkslateblue:483d8b darkslategray:2f4f4f darkslategrey:2f4f4f '
  + 'darkturquoise:00ced1 darkviolet:9400d3 deeppink:ff1493 deepskyblue:00bfff dimgray:696969 dimgrey:696969 '
  + 'dodgerblue:1e90ff firebrick:b22222 floralwhite:fffaf0 forestgreen:228b22 fuchsia:ff00ff gainsboro:dcdcdc '
  + 'ghostwhite:f8f8ff gold:ffd700 goldenrod:daa520 gray:808080 green:008000 greenyellow:adff2f grey:808080 honeydew:f0fff0 '
  + 'hotpink:ff69b4 indianred:cd5c5c indigo:4b0082 ivory:fffff0 khaki:f0e68c lavender:e6e6fa lavenderblush:fff0f5 '
  + 'lawngreen:7cfc00 lemonchiffon:fffacd lightblue:add8e6 lightcoral:f08080 lightcyan:e0ffff lightgoldenrodyellow:fafad2 '
  + 'lightgray:d3d3d3 lightgreen:90ee90 lightgrey:d3d3d3 lightpink:ffb6c1 lightsalmon:ffa07a lightseagreen:20b2aa '
  + 'lightskyblue:87cefa lightslategray:778899 lightslategrey:778899 lightsteelblue:b0c4de lightyellow:ffffe0 lime:00ff00 '
  + 'limegreen:32cd32 linen:faf0e6 magenta:ff00ff maroon:800000 mediumaquamarine:66cdaa mediumblue:0000cd '
  + 'mediumorchid:ba55d3 mediumpurple:9370db mediumseagreen:3cb371 mediumslateblue:7b68ee mediumspringgreen:00fa9a '
  + 'mediumturquoise:48d1cc mediumvioletred:c71585 midnightblue:191970 mintcream:f5fffa mistyrose:ffe4e1 moccasin:ffe4b5 '
  + 'navajowhite:ffdead navy:000080 oldlace:fdf5e6 olive:808000 olivedrab:6b8e23 orange:ffa500 orangered:ff4500 '
  + 'orchid:da70d6 palegoldenrod:eee8aa palegreen:98fb98 paleturquoise:afeeee palevioletred:db7093 papayawhip:ffefd5 '
  + 'peachpuff:ffdab9 peru:cd853f pink:ffc0cb plum:dda0dd powderblue:b0e0e6 purple:800080 rebeccapurple:663399 red:ff0000 '
  + 'rosybrown:bc8f8f royalblue:4169e1 saddlebrown:8b4513 salmon:fa8072 sandybrown:f4a460 seagreen:2e8b57 seashell:fff5ee '
  + 'sienna:a0522d silver:c0c0c0 skyblue:87ceeb slateblue:6a5acd slategray:708090 slategrey:708090 snow:fffafa '
  + 'springgreen:00ff7f steelblue:4682b4 tan:d2b48c teal:008080 thistle:d8bfd8 tomato:ff6347 turquoise:40e0d0 violet:ee82ee '
  + 'wheat:f5deb3 white:ffffff whitesmoke:f5f5f5 yellow:ffff00 yellowgreen:9acd32').split(' ').map(pair => pair.split(':') as [string, string]));

const HEX_COLOR = /^#([0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$/i;
const FUNCTION_COLOR = /^(rgba?|hsla?)\(([^()]*)\)$/i;

// One channel of rgb(): a number from 0 to 255 or a percentage.
function rgbChannel(part: string): number | null {
  const value = parseFloat(part);
  if (!/^[+-]?(\d+\.?\d*|\.\d+)%?$/.test(part) || !Number.isFinite(value)) return null;
  return Math.min(255, Math.max(0, part.endsWith('%') ? value * 2.55 : value));
}

function hslToRgb(hue: number, saturation: number, lightness: number): Rgb {
  const s = Math.min(1, Math.max(0, saturation));
  const l = Math.min(1, Math.max(0, lightness));
  const channel = (n: number) => {
    const k = (n + hue / 30) % 12;
    return 255 * (l - s * Math.min(l, 1 - l) * Math.max(-1, Math.min(k - 3, 9 - k, 1)));
  };
  return [channel(0), channel(8), channel(4)];
}

/**
 * The red, green and blue (0 to 255) of a colour a node or a frame can carry:
 * #rgb, #rgba, #rrggbb, #rrggbbaa, rgb(), rgba(), hsl(), hsla() or a CSS
 * colour name. Alpha is left out: a header or frame is read as if opaque.
 * Null for anything else.
 */
export function parseColor(value: unknown): Rgb | null {
  const text = String(value ?? '').trim().toLowerCase();
  const hex = HEX_COLOR.exec(text)?.[1] ?? NAMED_COLORS.get(text);
  if (hex) {
    const digits = hex.length <= 4 ? [...hex.slice(0, 3)].map(digit => digit + digit) : [0, 2, 4].map(at => hex.slice(at, at + 2));
    return digits.map(pair => parseInt(pair, 16)) as Rgb;
  }
  const call = FUNCTION_COLOR.exec(text);
  if (!call) return null;
  const parts = call[2].split(/[\s,/]+/).filter(Boolean);
  if (parts.length < 3 || parts.length > 4) return null;
  if (call[1].startsWith('rgb')) {
    const rgb = parts.slice(0, 3).map(rgbChannel);
    return rgb.every(channel => channel !== null) ? rgb as Rgb : null;
  }
  const hue = parseFloat(parts[0]);
  const [saturation, lightness] = parts.slice(1, 3).map(part => (/^\d+\.?\d*%$/.test(part) ? parseFloat(part) / 100 : NaN));
  if (!/^[+-]?\d+\.?\d*(deg)?$/.test(parts[0]) || !Number.isFinite(saturation) || !Number.isFinite(lightness)) return null;
  return hslToRgb(((hue % 360) + 360) % 360, saturation, lightness);
}

const hexOf = (rgb: Rgb) => `#${rgb.map(channel => Math.round(channel).toString(16).padStart(2, '0')).join('')}`;
// `percent` of the way from one colour to another.
const mixRgb = (from: Rgb, towards: Rgb, percent: number) => from.map((value, i) => value + (towards[i] - value) * percent / 100) as Rgb;

/** A colour as `#rrggbb`, null when parseColor cannot read it. */
export function hexColor(value: unknown): string | null {
  const rgb = parseColor(value);
  return rgb ? hexOf(rgb) : null;
}

/** WCAG relative luminance of a colour (parseColor), null for anything else. */
function luminanceOf(color: string): number | null {
  const rgb = parseColor(color);
  if (!rgb) return null;
  const [r, g, b] = rgb.map(value => {
    const c = value / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

const DARK_TEXT_LUMINANCE = luminanceOf(DARK_TEXT_ON_COLOR) ?? 0;

/** The WCAG contrast ratio of two colours (1 to 21); one parseColor cannot read counts as black. */
export function contrastRatio(a: string, b: string): number {
  const [x, y] = [luminanceOf(a) ?? 0, luminanceOf(b) ?? 0].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}

/**
 * `color` taken towards `towards` in steps of 5 % until it has `ratio`
 * against `against`; `color` itself when it has already.
 */
function untilContrast(color: string, towards: string, against: string, ratio: number): string {
  const from = parseColor(color);
  const to = parseColor(towards)!;
  let result = color;
  for (let share = 5; from && share <= 100 && contrastRatio(result, against) < ratio; share += 5) {
    result = hexOf(mixRgb(from, to, share));
  }
  return result;
}

/** Dark or white text, whichever has the higher contrast on a background (parseColor); white on one it cannot read. */
export function textColorOn(background: string): string {
  const luminance = luminanceOf(background);
  if (luminance === null) return '#ffffff';
  const onDark = (luminance + 0.05) / (DARK_TEXT_LUMINANCE + 0.05);
  const onWhite = 1.05 / (luminance + 0.05);
  return onDark > onWhite ? DARK_TEXT_ON_COLOR : '#ffffff';
}

/** The contrast a free port's ring keeps with the surfaces it is drawn on (WCAG, for a part of a control). */
export const PORT_RING_CONTRAST = 3;

// The background on which a ring is hardest to see, for light and for dark
// palettes: a port sits on the node's edge, so on the node surface and the
// canvas, and of those in the built-in palettes this is the darkest light one
// and the lightest dark one (typeColors.test.ts checks every palette). A ring
// is taken towards the opposite end until it stands out from it.
const RING_AGAINST = { light: '#eef3f4', dark: '#1e293b' } as const;
const RING_TOWARDS = { light: '#0f172a', dark: '#f8fafc' } as const;
const rings = new Map<string, string>();

/**
 * The ring of a free port of `color` in a light or a dark palette: the type's
 * colour, darkened (light) or lightened (dark) only as far as it takes to
 * stand out from the node and the canvas around it.
 */
export function portRingColor(color: string, mode: 'light' | 'dark'): string {
  const key = `${mode}:${color}`;
  const known = rings.get(key);
  if (known) return known;
  const ring = untilContrast(color, RING_TOWARDS[mode], RING_AGAINST[mode], PORT_RING_CONTRAST);
  rings.set(key, ring);
  return ring;
}

/** The contrast text keeps with what is behind it (WCAG AA for normal text). */
export const TEXT_CONTRAST = 4.5;

/**
 * The accent tint of a dark palette and the accent text drawn on it (a
 * selected rail button, a selected row): the accent darkened to a tint, and
 * the accent lightened only as far as it takes to read at 4.5:1 on that
 * tint. Null for a colour parseColor cannot read.
 */
export function darkAccentTints(accent: string): { tint: string; text: string } | null {
  const rgb = parseColor(accent);
  if (!rgb) return null;
  const tint = hexOf(mixRgb([0, 0, 0], rgb, 35));
  return { tint, text: untilContrast(hexOf(rgb), '#ffffff', tint, TEXT_CONTRAST) };
}

// The strongest tint of a status colour that the stylesheets put that colour on.
const STATUS_TINT = 14;

/**
 * A status colour as text on a tint of itself over `surface`: the colour, taken
 * towards `text` only as far as it takes to read there. The colour itself when
 * parseColor cannot read one of the three.
 */
export function textOnOwnTint(color: string, surface: string, text: string): string {
  const [own, ground] = [parseColor(color), parseColor(surface)];
  if (!own || !ground || !parseColor(text)) return color;
  return untilContrast(color, text, hexOf(mixRgb(ground, own, STATUS_TINT)), TEXT_CONTRAST);
}

// A frame's body is its colour at 9 % over the canvas (.bio-group-node in
// styles/canvas.css). Its title is hardest to read there on the darkest light canvas
// and the lightest dark canvas of the built-in palettes (canvasSecondPass.test.tsx
// checks every palette). Fluorescence's canvas is lighter still: its titles are
// lifted by one more step in styles/fluorescence.css.
const FRAME_TINT = 9;
const FRAME_CANVAS = { light: '#eef3f4', dark: '#1c1917' } as const;
const frameTitles = new Map<string, string>();

/**
 * The title of a frame of `color` in a light or a dark palette: the frame's
 * colour, darkened (light) or lightened (dark) as far as it takes to reach
 * 4.5:1 on the frame's tinted body. Near-black or near-white for a colour
 * parseColor cannot read.
 */
export function frameTitleColor(color: string, mode: 'light' | 'dark'): string {
  const key = `${mode}:${color}`;
  const known = frameTitles.get(key);
  if (known) return known;
  const from = hexColor(color) ?? RING_TOWARDS[mode];
  const body = hexOf(mixRgb(parseColor(FRAME_CANVAS[mode])!, parseColor(from)!, FRAME_TINT));
  const title = untilContrast(from, RING_TOWARDS[mode], body, TEXT_CONTRAST);
  frameTitles.set(key, title);
  return title;
}

/** The style variables of a frame: its title in light and in dark palettes (styles/canvas.css, .bio-group-node-label). */
export function frameTitleVars(color: string): Record<string, string> {
  return { '--bio-group-title-light': frameTitleColor(color, 'light'), '--bio-group-title-dark': frameTitleColor(color, 'dark') };
}

/** The style variables of a port handle: its type's colour, and its ring in light and in dark palettes (styles/ux/ports.css). */
export function portColorVars(type: string | null | undefined): Record<string, string> {
  const color = typeColor(type);
  return { '--port-color': color, '--port-ring-light': portRingColor(color, 'light'), '--port-ring-dark': portRingColor(color, 'dark') };
}
