// The colour a text really has and the ground it really stands on, worked out
// from the stylesheets: the test environment neither lays them out nor knows a
// pointer. A piece of markup is matched against every rule of src/styles in the
// order the editor loads them, with a chosen state (under the pointer, pressed,
// focused); custom properties, color-mix(), transparency and opacity are
// resolved as a browser resolves them.
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative, resolve } from 'node:path';
import postcss from 'postcss';
import { contrastRatio, parseColor } from '../../utils/typeColors';

const WEB = resolve(__dirname, '../../..');
const STYLES = join(WEB, 'src/styles');

export interface StyleRule {
  file: string;
  selector: string;
  declarations: Array<{ prop: string; value: string; important: boolean }>;
}

function cssFiles(dir: string): string[] {
  return readdirSync(dir).sort().flatMap(name => {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) return cssFiles(full);
    return name.endsWith('.css') ? [full] : [];
  });
}

/** Every stylesheet: the ones main.tsx imports in its order, then those that come with a component. */
function sheets(): string[] {
  const main = readFileSync(join(WEB, 'src/main.tsx'), 'utf8');
  const first = [...main.matchAll(/^import '\.\/styles\/([\w/-]+\.css)';/gm)].map(match => join(STYLES, match[1]));
  return [...first, ...cssFiles(join(WEB, 'src')).filter(file => !first.includes(file))];
}

/** The rules of the editor, one entry for each selector. Rules inside an at-rule (a narrow window, less motion) are left out. */
export const RULES: StyleRule[] = sheets().flatMap(file => {
  const found: StyleRule[] = [];
  postcss.parse(readFileSync(file, 'utf8')).walkRules(rule => {
    if (rule.parent?.type !== 'root') return;
    const declarations = rule.nodes.flatMap(node => (node.type === 'decl'
      ? [{ prop: node.prop, value: node.value.trim(), important: Boolean(node.important) }] : []));
    for (const selector of postcss.list.comma(rule.selector)) {
      found.push({ file: relative(STYLES, file).replace(/\\/g, '/'), selector: selector.replace(/\s+/g, ' '), declarations });
    }
  });
  return found;
});

// ---------------------------------------------------------------- matching

/** What the pointer and the keyboard do to a control. A pressed one is under the pointer, too. */
export const STATES = {
  'at rest': [],
  'under the pointer': ['hover'],
  pressed: ['hover', 'active', 'focus', 'focus-within'],
  focused: ['focus', 'focus-within', 'focus-visible'],
  'focused, under the pointer': ['hover', 'focus', 'focus-within', 'focus-visible'],
} as const;
export type State = keyof typeof STATES;

const inState = (selector: string, state: State) => selector.replace(/:(hover|active|focus-visible|focus-within|focus)(?![\w-])/g, (_all, name: string) => (
  (STATES[state] as readonly string[]).includes(name) ? ':not(#never)' : ':not(*)'));

type Weight = [ids: number, classes: number, elements: number];
const heavier = (a: Weight, b: Weight) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2];

/** The specificity of one selector; :is(), :not() and :has() weigh as much as their heaviest entry, :where() nothing. */
export function weightOf(selector: string): Weight {
  const total: Weight = [0, 0, 0];
  const add = (weight: Weight) => weight.forEach((value, i) => { total[i] += value; });
  let rest = selector.replace(/"[^"]*"|'[^']*'/g, '');
  for (let call = /:(is|not|has|where)\(/.exec(rest); call; call = /:(is|not|has|where)\(/.exec(rest)) {
    let end = call.index + call[0].length;
    for (let depth = 1; depth > 0; end += 1) depth += rest[end] === '(' ? 1 : rest[end] === ')' ? -1 : 0;
    if (call[1] !== 'where') {
      add(postcss.list.comma(rest.slice(call.index + call[0].length, end - 1)).map(weightOf).sort(heavier).at(-1)!);
    }
    rest = `${rest.slice(0, call.index)}${rest.slice(end)}`;
  }
  rest = rest.replace(/\[[^\]]*\]/g, () => { total[1] += 1; return ''; });
  rest = rest.replace(/::[\w-]+/g, () => { total[2] += 1; return ''; });
  rest = rest.replace(/:[\w-]+(\([^)]*\))?|\.[\w-]+/g, () => { total[1] += 1; return ''; });
  rest = rest.replace(/#[\w-]+/g, () => { total[0] += 1; return ''; });
  total[2] += (rest.match(/[a-z][\w-]*/gi) ?? []).length;
  return total;
}

const PAINTED = /^(color|background|background-color|opacity|--[\w-]+)$/;
const paintRules = RULES.flatMap((rule, order) => {
  const declarations = rule.declarations.filter(entry => PAINTED.test(entry.prop));
  if (!declarations.length || rule.selector.includes('::')) return [];
  // The classes an element or a parent must have: a cheap first look.
  const outside = rule.selector.replace(/"[^"]*"/g, '').replace(/:(is|not|has|where)\(.*\)/g, '');
  const needs = [...outside.matchAll(/\.([\w-]+)/g)].map(match => match[1]);
  return [{ ...rule, declarations, order, needs, weight: weightOf(rule.selector) }];
});

/** Whether a rule with this selector applies to the element in one of the states. */
export function appliesTo(element: Element, selector: string): boolean {
  return (Object.keys(STATES) as State[]).some(state => element.matches(inState(selector, state)));
}

/** The winning declarations for an element: important before normal, its own style before a rule, then weight, then order. */
function declared(element: Element, state: State): Map<string, string> {
  const classes = new Set<string>();
  for (let at: Element | null = element; at; at = at.parentElement) at.classList.forEach(name => classes.add(name));
  const all: Array<{ prop: string; value: string; rank: number[] }> = [];
  for (const rule of paintRules) {
    if (!rule.needs.every(name => classes.has(name)) || !element.matches(inState(rule.selector, state))) continue;
    for (const { prop, value, important } of rule.declarations) all.push({ prop, value, rank: [important ? 1 : 0, 0, ...rule.weight, rule.order] });
  }
  postcss.parse(`x{${element.getAttribute('style') ?? ''}}`).walkDecls(entry => {
    all.push({ prop: entry.prop, value: entry.value, rank: [entry.important ? 1 : 0, 1, 0, 0, 0, 0] });
  });
  const winners = new Map<string, { value: string; rank: number[] }>();
  for (const { prop, value, rank } of all) {
    const name = prop === 'background-color' ? 'background' : prop;
    const before = winners.get(name);
    const first = before ? rank.findIndex((part, i) => part !== before.rank[i]) : 0;
    if (!before || first < 0 || rank[first] > before.rank[first]) winners.set(name, { value, rank });
  }
  return new Map([...winners].map(([prop, { value }]) => [prop, value]));
}

// ---------------------------------------------------------------- colours

type Rgba = [red: number, green: number, blue: number, alpha: number];
const CLEAR: Rgba = [0, 0, 0, 0];

/** The parts of a function's argument list, not cut inside a nested call. */
const args = (text: string) => postcss.list.comma(text);

/** Puts the values of the custom properties into a declaration; null when one of them has none. */
function fill(value: string, vars: Map<string, string>): string | null {
  const at = value.indexOf('var(');
  if (at < 0) return value;
  let end = at + 4;
  for (let depth = 1; depth > 0; end += 1) depth += value[end] === '(' ? 1 : value[end] === ')' ? -1 : 0;
  const [name, ...fallback] = args(value.slice(at + 4, end - 1));
  const known = vars.get(name) ?? (fallback.length ? fallback.join(', ') : null);
  if (known === null) return null;
  return fill(`${value.slice(0, at)}${known}${value.slice(end)}`, vars);
}

function read(value: string, current: Rgba): Rgba {
  const text = value.trim();
  if (text === 'transparent' || text === 'none') return CLEAR;
  if (/^currentcolor$/i.test(text)) return current;
  const mix = /^color-mix\(in srgb,(.*)\)$/s.exec(text);
  if (mix) {
    const [first, second] = args(mix[1]).map(part => /^(.*?)(?:\s+([\d.]+)%)?$/s.exec(part.trim())!);
    const share = (first[2] ? Number(first[2]) : second[2] ? 100 - Number(second[2]) : 50) / 100;
    const [a, b] = [read(first[1], current), read(second[1], current)];
    const alpha = a[3] * share + b[3] * (1 - share);
    const channel = (i: number) => (alpha ? (a[i] * a[3] * share + b[i] * b[3] * (1 - share)) / alpha : 0);
    return [channel(0), channel(1), channel(2), alpha];
  }
  const rgb = parseColor(text);
  if (!rgb) throw new Error(`cannot read the colour '${text}'`);
  const alpha = /^rgba?\([^)]*[,/]\s*([\d.]+)\s*\)$/.exec(text);
  const four = /^rgba\(/.test(text) || text.includes('/');
  return [...rgb, four && alpha ? Number(alpha[1]) : 1] as Rgba;
}

const over = (top: Rgba, below: Rgba): Rgba => {
  const mixed = [0, 1, 2].map(i => top[i] * top[3] + below[i] * (1 - top[3]));
  return [mixed[0], mixed[1], mixed[2], 1];
};
const hex = (rgb: Rgba) => `#${rgb.slice(0, 3).map(channel => Math.round(channel).toString(16).padStart(2, '0')).join('')}`;

export interface PaintedText { text: string; ground: string; ratio: number }

/**
 * How the text of `element` is seen in the page as it is: its colour, the
 * ground under it and the contrast of the two. The palette is the one applied
 * to the document; the outermost element of the markup must have a ground.
 */
export function paintedText(element: Element, state: State): PaintedText {
  const chain: Element[] = [];
  for (let at: Element | null = element; at; at = at.parentElement) chain.unshift(at);
  let vars = new Map<string, string>();
  let colour: Rgba = [0, 0, 0, 1];
  const layers = chain.map(at => {
    const own = declared(at, state);
    const inherited = vars;
    vars = new Map(inherited);
    const properties = [...own].filter(([prop]) => prop.startsWith('--'));
    properties.forEach(([prop, value]) => vars.set(prop, value));
    // A property reads the others as they stand on this element. One that needs
    // a value only a library's own stylesheet gives (React Flow) stays without.
    for (const [prop, value] of properties) {
      const filled = fill(value, vars);
      if (filled === null) vars.delete(prop);
      else vars.set(prop, filled);
    }
    // Such a colour is inherited, such a ground is clear: what CSS does then.
    const text = fill(own.get('color') ?? 'inherit', vars) ?? 'inherit';
    if (text !== 'inherit') colour = read(text, colour);
    const background = fill(own.get('background') ?? 'transparent', vars) ?? 'transparent';
    return { background: read(background, colour), opacity: Number(own.get('opacity') ?? 1) };
  });
  const paint = (withText: boolean) => {
    const from = (i: number, below: Rgba): Rgba => {
      if (i === layers.length) return withText ? over(colour, below) : below;
      const inside = from(i + 1, over(layers[i].background, below));
      return over([inside[0], inside[1], inside[2], layers[i].opacity], below);
    };
    return hex(from(0, [255, 255, 255, 1]));
  };
  const [text, ground] = [paint(true), paint(false)];
  return { text, ground, ratio: contrastRatio(text, ground) };
}
