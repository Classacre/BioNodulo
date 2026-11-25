#!/usr/bin/env node
// Compares two builds' CSS rule by rule.
//
//   node scripts/css-diff.mjs <before> <after>
//
// Each side is a CSS file, a build directory (dist/ or dist/assets/: the entry stylesheet, then the
// App chunk's, then the others by name, which is the order a session loads them in) or a
// comma-separated list of those, read in that order. Every rule is cut into one entry per selector:
// (at-rule context, selector, declarations), with whitespace and comments normalised, so a rule
// written in another file or with its selectors grouped differently compares equal. A @keyframes
// or @font-face block is one entry.
//
// Prints the entries found on only one side ("-" before, "+" after), then "order:" pairs of entries
// found on both sides whose order changed while they can style the same element: equal specificity,
// a class, id or element in common in the last compound selector (or one that matches any element),
// and a property in common (shorthands included), whatever at-rule each sits in. Exits 1 when it printed anything.
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { basename, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import postcss from 'postcss';

/** CSS files of a build directory in the order a session loads them. */
function buildStylesheets(dir) {
  const assets = readdirSync(dir).some(name => name === 'assets') ? join(dir, 'assets') : dir;
  const rank = name => (name.startsWith('index-') ? 0 : name.startsWith('App-') ? 1 : 2);
  return readdirSync(assets)
    .filter(name => name.endsWith('.css'))
    .sort((a, b) => rank(a) - rank(b) || (a < b ? -1 : a > b ? 1 : 0))
    .map(name => join(assets, name));
}

export function readSide(spec) {
  return spec.split(',').flatMap(part => (statSync(part).isDirectory() ? buildStylesheets(part) : [part]))
    .map(file => readFileSync(file, 'utf8')).join('\n');
}

const squash = text => text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\s+/g, ' ').trim();

function normalizeValue(value) {
  return squash(value).replace(/\s*,\s*/g, ',').replace(/\(\s+/g, '(').replace(/\s+\)/g, ')');
}

function normalizeParams(params) {
  return normalizeValue(params).replace(/\s*:\s*/g, ':');
}

function normalizeSelector(selector) {
  return squash(selector).replace(/\s*([>+~])\s*/g, '$1').replace(/\s*,\s*/g, ',');
}

function context(node) {
  const chain = [];
  for (let parent = node.parent; parent && parent.type !== 'root'; parent = parent.parent) {
    if (parent.type === 'atrule') chain.unshift(`@${parent.name} ${normalizeParams(parent.params)}`.trim());
  }
  return chain.join(' | ');
}

const BLOCK_AT_RULES = /^(-[a-z]+-)?(keyframes|font-face|page|property|counter-style)$/i;

function insideBlock(node) {
  for (let parent = node.parent; parent; parent = parent.parent) {
    if (parent.type === 'atrule' && BLOCK_AT_RULES.test(parent.name)) return true;
  }
  return false;
}

/** The entries of a stylesheet in source order. */
export function entries(css) {
  const root = postcss.parse(css);
  const out = [];
  root.walk(node => {
    if (insideBlock(node)) return;
    if (node.type === 'atrule' && BLOCK_AT_RULES.test(node.name)) {
      const body = [];
      node.walkDecls(decl => {
        const where = decl.parent.type === 'rule' ? `${normalizeSelector(decl.parent.selector)}{` : '';
        body.push(`${where}${decl.prop}:${normalizeValue(decl.value)}${decl.important ? '!important' : ''}`);
      });
      out.push({ context: context(node), selector: `@${node.name} ${normalizeParams(node.params)}`.trim(), props: [], declarations: body.join(';') });
      return;
    }
    if (node.type !== 'rule') return;
    const decls = node.nodes.filter(child => child.type === 'decl');
    const declarations = decls
      .map(decl => `${decl.prop.toLowerCase()}:${normalizeValue(decl.value)}${decl.important ? '!important' : ''}`)
      .join(';');
    const props = decls.map(decl => decl.prop.toLowerCase());
    for (const selector of node.selectors) {
      out.push({ context: context(node), selector: normalizeSelector(selector), props, declarations });
    }
  });
  return out;
}

const keyOf = entry => `${entry.context} || ${entry.selector} { ${entry.declarations} }`;

function strip(selector) {
  return selector.replace(/\[[^\]]*\]/g, '[]').replace(/"[^"]*"|'[^']*'/g, '""');
}

/** [ids, classes + attributes + pseudo-classes, elements + pseudo-elements]; :where() counts nothing. */
export function specificity(selector) {
  let text = strip(selector);
  for (let prev = ''; prev !== text;) {
    prev = text;
    text = text.replace(/:where\([^()]*\)/g, '');
  }
  text = text.replace(/:(not|is|has)\(/g, ' ').replace(/[()]/g, ' ');
  const ids = (text.match(/#[\w-]+/g) ?? []).length;
  const pseudoElements = (text.match(/::[\w-]+/g) ?? []).length;
  const classes = (text.match(/\.[\w-]+|\[\]|(?<!:):[\w-]+/g) ?? []).length;
  const elements = (text.replace(/[#.:][\w-]+|\[\]/g, ' ').match(/(^|[\s>+~])[a-z][\w-]*/gi) ?? []).length;
  return [ids, classes, elements + pseudoElements];
}

/** Classes, ids and the element name of the last compound selector; null when it matches any element. */
export function subject(selector) {
  const compounds = strip(selector).split(/[\s>+~]+/).filter(Boolean);
  const last = (compounds.at(-1) ?? '').replace(/:(not|is|where|has)\([^()]*\)/g, '').replace(/::?[\w-]+(\([^()]*\))?/g, '');
  const names = new Set(last.match(/[.#][\w-]+/g) ?? []);
  const element = last.match(/^[a-z][\w-]*/i);
  if (element) names.add(element[0].toLowerCase());
  return names.size ? names : null;
}

const SIDES = ['top', 'right', 'bottom', 'left'];
function longhandRoot(prop) {
  if (prop.startsWith('--')) return prop;
  if (SIDES.includes(prop) || prop === 'inset') return 'inset';
  return prop.replace(/^-(webkit|moz|ms|o)-/, '').split('-')[0];
}

function canMeet(a, b) {
  const sa = specificity(a.selector);
  const sb = specificity(b.selector);
  if (sa.some((value, i) => value !== sb[i])) return false;
  const na = subject(a.selector);
  const nb = subject(b.selector);
  if (na && nb && ![...na].some(name => nb.has(name))) return false;
  const pa = new Set(a.props.map(longhandRoot));
  return b.props.some(prop => pa.has(longhandRoot(prop)));
}

/** Entries on one side only, and pairs on both sides whose order changed and that can meet. */
export function diff(beforeCss, afterCss) {
  const before = entries(beforeCss);
  const after = entries(afterCss);
  const pool = new Map();
  after.forEach((entry, index) => {
    const key = keyOf(entry);
    if (!pool.has(key)) pool.set(key, []);
    pool.get(key).push(index);
  });
  // Copies are matched from the last one back: of two equal rules the later one
  // decides, so a removed copy is an earlier one.
  const removed = [];
  const matched = [];
  for (let i = before.length - 1; i >= 0; i -= 1) {
    const slots = pool.get(keyOf(before[i]));
    if (slots?.length) matched.unshift({ entry: before[i], at: slots.pop() });
    else removed.unshift(before[i]);
  }
  const taken = new Set(matched.map(match => match.at));
  const added = after.filter((_, index) => !taken.has(index));

  const reordered = [];
  for (let i = 0; i < matched.length; i += 1) {
    for (let j = i + 1; j < matched.length; j += 1) {
      if (matched[j].at > matched[i].at) continue;
      if (canMeet(matched[i].entry, matched[j].entry)) reordered.push([matched[i].entry, matched[j].entry]);
    }
  }
  return { removed, added, reordered };
}

function main() {
  const [beforeSpec, afterSpec] = process.argv.slice(2);
  if (!beforeSpec || !afterSpec) {
    console.error('usage: node scripts/css-diff.mjs <before> <after>');
    process.exitCode = 64;
    return;
  }
  const { removed, added, reordered } = diff(readSide(beforeSpec), readSide(afterSpec));
  for (const entry of removed) console.log(`- ${keyOf(entry)}`);
  for (const entry of added) console.log(`+ ${keyOf(entry)}`);
  if (reordered.length) console.log('order:');
  for (const [first, second] of reordered) console.log(`  ${keyOf(first)}\n    now after ${keyOf(second)}`);
  console.error(`${basename(beforeSpec)} -> ${basename(afterSpec)}: ${removed.length} only before, ${added.length} only after, ${reordered.length} reordered pairs`);
  process.exitCode = removed.length || added.length || reordered.length ? 1 : 0;
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) main();
