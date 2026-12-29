#!/usr/bin/env node
// Reports CSS in src/ that nothing uses.
//
//   node scripts/find-unused-css.mjs     prints one line per finding and exits 1 when there is any
//
// (a) a class that a stylesheet under src/ selects and that no source file names: not as a string,
//     not as part of a template literal, not in index.html. A class built around a substitution
//     counts as named when it starts with the part before it (if that ends in "-" or "_") and ends
//     with the part after it (if that starts with "-" or "_"): `node-status-${status}`,
//     `${base}--open`; so does a string ending in "-" that is joined to a value
//     ('node-status-' + status). A template given to key, id, htmlFor, name, data-testid or an
//     aria- attribute builds no class. A class that appears only inside :not() is not reported,
//     because the rule still applies.
// (b) a @keyframes that no animation in src/ names (in a stylesheet or a script string).
// (c) a var(--x) in src/ (stylesheets and scripts) whose custom property is defined nowhere: not in
//     a stylesheet under src/ or one the editor imports from a package (which also offers the
//     properties it reads as hooks), not in the runtime palette
//     tokens (ALL_PALETTE_TOKENS in src/state/palettes.ts), and not set from a script (a '--x'
//     string that is not inside var()). A fallback value does not make a reference defined.
//
// Test files do not count as users. scripts/css-allowlist.json lists class prefixes, classes and
// custom properties that another program draws or sets, each with the reason.
import { readFileSync, readdirSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join, relative, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import postcss from 'postcss';
import { startedDirectly } from './started-directly.mjs';

const require = createRequire(import.meta.url);
const ts = require('typescript');

const webRoot = join(dirname(fileURLToPath(import.meta.url)), '..');
const srcRoot = join(webRoot, 'src');

const TEST_FILE = /(^|[\\/])test[\\/]|\.(test|spec)\.[jt]sx?$/;
const TOKEN = /[A-Za-z0-9_-]+/g;
const VAR_USE = /var\(\s*(--[A-Za-z0-9_-]+)/g;
const CUSTOM_PROPERTY = /--[A-Za-z0-9_-]+/g;

function walk(dir, accept, out = []) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) walk(path, accept, out);
    else if (accept(path)) out.push(path);
  }
  return out;
}

/** Selector text without attribute values, quoted strings and the inside of :not(). */
function selectorSkeleton(selector) {
  let text = selector.replace(/\[[^\]]*\]/g, '[]').replace(/"[^"]*"|'[^']*'/g, '""');
  // :not() may nest; strip from the innermost out.
  for (let prev = ''; prev !== text;) {
    prev = text;
    text = text.replace(/:not\([^()]*\)/g, '');
  }
  return text;
}

/** The class names a selector needs (escaped characters are read as written). */
export function selectorClasses(selector) {
  const found = new Set();
  for (const match of selectorSkeleton(selector).matchAll(/\.((?:\\.|[A-Za-z0-9_-])+)/g)) {
    found.add(match[1].replace(/\\(.)/g, '$1'));
  }
  return found;
}

function insideKeyframes(node) {
  for (let parent = node.parent; parent; parent = parent.parent) {
    if (parent.type === 'atrule' && /keyframes$/i.test(parent.name)) return true;
  }
  return false;
}

/** Classes, keyframes, and custom-property definitions and uses of one stylesheet. */
export function readStylesheet(css, from = 'inline.css') {
  const root = postcss.parse(css, { from });
  const classes = new Map();
  const keyframes = new Map();
  const animations = new Set();
  const defined = new Set();
  const used = new Map();
  root.walkAtRules(/keyframes$/i, rule => {
    if (!keyframes.has(rule.params)) keyframes.set(rule.params, rule.source?.start?.line ?? 0);
  });
  root.walkRules(rule => {
    if (insideKeyframes(rule)) return;
    for (const name of selectorClasses(rule.selector)) {
      if (!classes.has(name)) classes.set(name, rule.source?.start?.line ?? 0);
    }
  });
  root.walkDecls(decl => {
    if (decl.prop.startsWith('--')) defined.add(decl.prop);
    if (/^animation(-name)?$/i.test(decl.prop)) (decl.value.match(TOKEN) ?? []).forEach(word => animations.add(word));
    for (const match of decl.value.matchAll(VAR_USE)) {
      if (!used.has(match[1])) used.set(match[1], decl.source?.start?.line ?? 0);
    }
  });
  return { classes, keyframes, animations, defined, used };
}

// A template literal in one of these places builds an id, a key or a test hook, not a class name.
const NOT_A_CLASS = /^(key|id|htmlFor|for|aria-[a-z]+|data-testid|testId|name)$/;

function builtFor(node) {
  let parent = node.parent;
  if (parent?.kind === ts.SyntaxKind.JsxExpression) parent = parent.parent;
  if (parent?.kind === ts.SyntaxKind.JsxAttribute || parent?.kind === ts.SyntaxKind.PropertyAssignment) {
    return parent.name.getText();
  }
  return '';
}

/**
 * The class names a script names, the class patterns it builds (a fixed start and/or end around a
 * substitution, or a string ending in "-" that is concatenated), the custom properties it reads
 * through var() and the ones it sets.
 */
export function readScript(code, fileName = 'inline.tsx') {
  const source = ts.createSourceFile(fileName, code, ts.ScriptTarget.Latest, true,
    fileName.endsWith('x') ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  const tokens = new Set();
  const patterns = [];
  const varUses = new Map();
  const setProperties = new Set();
  const setPrefixes = new Set();

  // A plain string that ends in "-" ('node-status-' + status) starts the class names it is joined to.
  const readText = (text, line, joinable = false) => {
    for (const word of text.match(TOKEN) ?? []) {
      tokens.add(word);
    }
    const joined = joinable && text.match(/[A-Za-z0-9][A-Za-z0-9_-]*[-_]$/);
    if (joined) patterns.push({ prefix: joined[0], suffix: '' });
    const reads = new Set();
    for (const match of text.matchAll(VAR_USE)) {
      reads.add(match.index + match[0].indexOf('--'));
      if (!varUses.has(match[1])) varUses.set(match[1], line);
    }
    for (const match of text.matchAll(CUSTOM_PROPERTY)) {
      if (!reads.has(match.index)) setProperties.add(match[0]);
    }
  };

  const readTemplate = node => {
    const line = source.getLineAndCharacterOfPosition(node.getStart(source)).line + 1;
    const pieces = [node.head.text, ...node.templateSpans.map(span => span.literal.text)];
    pieces.forEach(piece => readText(piece, line));
    const classLike = !NOT_A_CLASS.test(builtFor(node));
    for (let i = 0; i < pieces.length - 1; i += 1) {
      const before = pieces[i].match(/[A-Za-z0-9_-]+$/)?.[0] ?? '';
      const after = pieces[i + 1].match(/^[A-Za-z0-9_-]+/)?.[0] ?? '';
      const setsProperty = before.match(/--[A-Za-z0-9_-]+$/)?.[0];
      if (setsProperty && !/var\(\s*--[A-Za-z0-9_-]*$/.test(pieces[i])) setPrefixes.add(setsProperty);
      if (!classLike) continue;
      const prefix = /[-_]$/.test(before) ? before : '';
      const suffix = /^[-_]/.test(after) ? after : '';
      if (prefix || suffix) patterns.push({ prefix, suffix });
    }
  };

  const visit = node => {
    if (node.kind === ts.SyntaxKind.StringLiteral || node.kind === ts.SyntaxKind.NoSubstitutionTemplateLiteral) {
      readText(node.text, source.getLineAndCharacterOfPosition(node.getStart(source)).line + 1, true);
    } else if (node.kind === ts.SyntaxKind.TemplateExpression) {
      readTemplate(node);
    }
    ts.forEachChild(node, visit);
  };
  visit(source);
  return { tokens, patterns, varUses, setProperties, setPrefixes };
}

/** The runtime palette token names (ALL_PALETTE_TOKENS) as custom properties. */
export function paletteProperties(code) {
  const list = code.match(/ALL_PALETTE_TOKENS[^=]*=\s*\[([\s\S]*?)\];/);
  if (!list) throw new Error('ALL_PALETTE_TOKENS not found in src/state/palettes.ts');
  return new Set([...list[1].matchAll(/'([^']+)'/g)].map(match => `--${match[1]}`));
}

function covered(name, { tokens, patterns }, allow) {
  if (tokens.has(name) || allow.classes.has(name)) return true;
  if (allow.classPrefixes.some(prefix => name.startsWith(prefix))) return true;
  return patterns.some(({ prefix, suffix }) => name.length > prefix.length + suffix.length
    && name.startsWith(prefix) && name.endsWith(suffix));
}

/**
 * Findings for a set of stylesheets and scripts.
 * stylesheets: [{ file, css }]; scripts: [{ file, code }]; texts: other files whose words count as
 * class names (index.html); vendorCss: stylesheets from packages (their definitions count).
 */
export function findUnused({ stylesheets, scripts, texts = [], vendorCss = [], palette = new Set(), allowlist = {} }) {
  const allow = {
    classPrefixes: Object.keys(allowlist.classPrefixes ?? {}),
    classes: new Set(Object.keys(allowlist.classes ?? {})),
    properties: new Set(Object.keys(allowlist.properties ?? {})),
  };
  const names = { tokens: new Set(), patterns: [] };
  const defined = new Set(palette);
  const definedPrefixes = new Set();
  const uses = [];

  for (const { file, code } of scripts) {
    const read = readScript(code, file);
    read.tokens.forEach(token => names.tokens.add(token));
    names.patterns.push(...read.patterns);
    read.setProperties.forEach(property => defined.add(property));
    read.setPrefixes.forEach(prefix => definedPrefixes.add(prefix));
    for (const [property, line] of read.varUses) uses.push({ property, file, line });
  }
  for (const text of texts) for (const word of text.match(TOKEN) ?? []) names.tokens.add(word);
  // A property a package's stylesheet reads is a hook it offers (React Flow's --xy-node-background-color
  // falls back to --xy-node-background-color-default): reading it with the same fallback is defined.
  for (const css of vendorCss) {
    const vendor = readStylesheet(css);
    vendor.defined.forEach(property => defined.add(property));
    vendor.used.forEach((_, property) => defined.add(property));
  }

  const read = stylesheets.map(({ file, css }) => ({ file, ...readStylesheet(css, file) }));
  const animations = new Set();
  for (const sheet of read) {
    sheet.defined.forEach(property => defined.add(property));
    sheet.animations.forEach(name => animations.add(name));
  }

  const findings = [];
  for (const sheet of read) {
    for (const [name, line] of sheet.classes) {
      if (!covered(name, names, allow)) findings.push(`${sheet.file}:${line}: unused class .${name}`);
    }
    for (const [name, line] of sheet.keyframes) {
      if (!animations.has(name) && !names.tokens.has(name)) findings.push(`${sheet.file}:${line}: unused keyframes ${name}`);
    }
    for (const [property, line] of sheet.used) uses.push({ property, file: sheet.file, line });
  }
  const isDefined = property => defined.has(property) || allow.properties.has(property)
    || [...definedPrefixes].some(prefix => property.startsWith(prefix));
  for (const { property, file, line } of uses) {
    if (!isDefined(property)) findings.push(`${file}:${line}: undefined custom property ${property}`);
  }
  return findings;
}

function main() {
  const rel = path => relative(webRoot, path).split(sep).join('/');
  const stylesheets = walk(srcRoot, path => path.endsWith('.css'))
    .map(file => ({ file: rel(file), css: readFileSync(file, 'utf8') }));
  const scripts = walk(srcRoot, path => /\.(ts|tsx)$/.test(path) && !TEST_FILE.test(relative(srcRoot, path)))
    .map(file => ({ file: rel(file), code: readFileSync(file, 'utf8') }));
  const vendorCss = [require.resolve('@xyflow/react/dist/style.css')].map(file => readFileSync(file, 'utf8'));
  const findings = findUnused({
    stylesheets,
    scripts,
    texts: [readFileSync(join(webRoot, 'index.html'), 'utf8')],
    vendorCss,
    palette: paletteProperties(readFileSync(join(srcRoot, 'state', 'palettes.ts'), 'utf8')),
    allowlist: JSON.parse(readFileSync(join(webRoot, 'scripts', 'css-allowlist.json'), 'utf8')),
  });
  for (const finding of findings) console.log(finding);
  process.exitCode = findings.length ? 1 : 0;
}

if (startedDirectly(import.meta.url)) main();
