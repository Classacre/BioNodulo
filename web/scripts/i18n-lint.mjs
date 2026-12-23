#!/usr/bin/env node
// Checks the locale files against each other and against the source that uses them.
//
//   node scripts/i18n-lint.mjs            fails on (a) to (d) and (f) to (j)
//   node scripts/i18n-lint.mjs --unused   prints (e) and always exits 0
//
// English comes in parts: locales/en.ts holds what the start-up path shows, and
// locales/en-surfaces/<group>.ts the strings of the group <group> that only surfaces
// loaded on first use show. A module that shows such strings imports their part, so the
// part travels in the module's chunk and is registered before it renders. es.ts is one
// file with every key.
//
// (a) a key present in only one locale (English counted over all its parts)
// (b) a key ending in _plural (i18next 21+ ignores that suffix; use _one / _other)
// (c) a static key used in source (t('a.b'), i18nKey / *Key: 'a.b') that en does not define
// (d) a t() call (also i18n.t, tRef.current, translate) that carries its own English, as a defaultValue option or a string second argument
//     (a defaultValue computed from data, such as a custom palette's name, is allowed)
// (e) en keys that no source file names and that sit under no dynamic prefix
//
// (f) start-up code that uses a key of a surface part (the first paint would show the key)
// (g) a surface part imported on the start-up path (its strings would be start-up bytes again)
// (h) a module off the start-up path that uses a key of a part it does not import, or imports a
//     part it uses no key of
// (i) a key in en.ts that only surfaces loaded on first use show (it belongs in their part),
//     except for SHARED_GROUPS
// (j) a part that holds another group than its name, or a key defined twice
//
// "Uses" is generous on purpose: a string literal equal to a key, a literal ending in a dot and the
// head of a template literal (all keys below it) count wherever they appear, since a key passed
// around as data is shown by whoever receives it. The start-up path is the static import closure
// of START_UP_ROOTS (scripts/check-bundle-size.mjs measures the same graph in the build).
//
// Dynamic prefixes are the static heads of template-literal keys and string literals ending in
// a dot, plus scripts/i18n-dynamic-prefixes.json for keys built in ways a parser cannot follow.
import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join, relative, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { startedDirectly } from './started-directly.mjs';

const require = createRequire(import.meta.url);
const ts = require('typescript');

const webRoot = join(dirname(fileURLToPath(import.meta.url)), '..');
const srcRoot = join(webRoot, 'src');
const localeDir = join(srcRoot, 'i18n', 'locales');

// The entry and the App chunk it loads: everything they import statically is fetched before the first paint.
export const START_UP_ROOTS = ['main.tsx', 'App.tsx'].map(file => join(srcRoot, file));
// Groups that nearly every surface shows a word of: they stay whole in en.ts.
export const SHARED_GROUPS = new Set(['common', 'errors']);

const PLURAL_SUFFIX = /_(zero|one|two|few|many|other)$/;
const KEY_SHAPE = /^[A-Za-z][\w-]*(\.[\w-]+)+$/;
// translate is the name helpers give a t they receive as a parameter (timeAgo in the collab panels).
const TRANSLATE_CALLEES = new Set(['t', 'tr', 'translate']);

// A surface part registers itself through addSurfaceStrings; read here, it only hands its strings back.
function partRequire(specifier) {
  return specifier.endsWith('/surfaceStrings') ? { addSurfaceStrings: strings => strings } : require(specifier);
}

export function loadLocale(file, load = require) {
  const source = readFileSync(file, 'utf8');
  const { outputText } = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  });
  const module = { exports: {} };
  new Function('exports', 'module', 'require', outputText)(module.exports, module, load);
  return module.exports.default;
}

/** The English parts: start-up keys, the keys of each surface part, all keys, and (j) problems. */
export function loadEnglish(dir = localeDir) {
  const startUp = flatten(loadLocale(join(dir, 'en.ts')));
  const all = new Map(startUp);
  const partOf = new Map();
  const parts = new Map();
  const problems = [];
  const partsDir = join(dir, 'en-surfaces');
  const names = readdirSync(partsDir).filter(name => name.endsWith('.ts')).sort();
  for (const name of names) {
    const file = join(partsDir, name);
    const group = name.slice(0, -'.ts'.length);
    const tree = loadLocale(file, partRequire) ?? {};
    const groups = Object.keys(tree);
    if (groups.length !== 1 || groups[0] !== group) {
      problems.push(`en-surfaces/${name} must hold the group ${group} only; it holds ${groups.join(', ') || 'nothing'}`);
    }
    const keys = flatten(tree);
    parts.set(file, keys);
    for (const [key, value] of keys) {
      if (all.has(key)) problems.push(`${key} is defined in ${partOf.has(key) ? `en-surfaces/${partOf.get(key)}` : 'en.ts'} and en-surfaces/${name}`);
      else {
        all.set(key, value);
        partOf.set(key, name);
      }
    }
  }
  return { startUp, parts, partOf, all, problems };
}

export function flatten(tree, prefix = '', into = new Map()) {
  for (const [key, value] of Object.entries(tree)) {
    const path = prefix ? `${prefix}.${key}` : key;
    if (typeof value === 'string') into.set(path, value);
    else flatten(value, path, into);
  }
  return into;
}

function isTestFile(path) {
  const rel = relative(srcRoot, path).split(sep).join('/');
  return rel.startsWith('test/') || /\.(test|spec)\.tsx?$/.test(rel) || rel.includes('/__tests__/');
}

function sourceFiles(dir = srcRoot, into = []) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) {
      if (path !== localeDir) sourceFiles(path, into);
    } else if (/\.tsx?$/.test(entry.name) && !entry.name.endsWith('.d.ts') && !isTestFile(path)) {
      into.push(path);
    }
  }
  return into;
}

function literalText(node) {
  if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) return node.text;
  return undefined;
}

// The literal keys a key argument can evaluate to: 'a.b', cond ? 'a.b' : 'c.d', ('a.b').
function literalKeys(node) {
  if (!node) return [];
  if (ts.isParenthesizedExpression(node) || ts.isAsExpression(node)) return literalKeys(node.expression);
  if (ts.isConditionalExpression(node)) return [...literalKeys(node.whenTrue), ...literalKeys(node.whenFalse)];
  if (ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.QuestionQuestionToken) {
    return literalKeys(node.right);
  }
  const text = literalText(node);
  return text === undefined ? [] : [text];
}

// A fallback computed from data (a palette's own name, an unknown status) is not inline copy;
// one that spells out text is.
function carriesText(node) {
  if (ts.isTemplateExpression(node)) return true;
  const text = literalText(node);
  if (text !== undefined) return text.trim() !== '';
  return ts.forEachChild(node, child => carriesText(child) || undefined) ?? false;
}

function isTranslateCall(node) {
  const callee = node.expression;
  if (ts.isIdentifier(callee)) return TRANSLATE_CALLEES.has(callee.text);
  if (!ts.isPropertyAccessExpression(callee)) return false;
  // i18n.t(...) and the ref that keeps the latest t for callbacks: tRef.current(...).
  if (callee.name.text === 't') return true;
  return callee.name.text === 'current' && ts.isIdentifier(callee.expression) && callee.expression.text === 'tRef';
}

function propertyName(node) {
  if (ts.isIdentifier(node) || ts.isStringLiteral(node)) return node.text;
  return undefined;
}

// The module a relative import names, if it is a source file: './x' is x.ts, x.tsx or x/index.ts(x).
export function resolveImport(from, specifier) {
  if (!specifier.startsWith('.')) return undefined;
  const base = join(dirname(from), specifier);
  for (const candidate of [base, `${base}.ts`, `${base}.tsx`, join(base, 'index.ts'), join(base, 'index.tsx')]) {
    if (/\.tsx?$/.test(candidate) && existsSync(candidate) && statSync(candidate).isFile()) return candidate;
  }
  return undefined;
}

// import x from, import './x', export ... from: everything but `import type` / `export type`, which
// the build erases (an import whose names are all inline `type` ones still loads the module).
function staticSpecifier(node) {
  if (ts.isImportDeclaration(node) && !node.importClause?.isTypeOnly) return node.moduleSpecifier;
  if (ts.isExportDeclaration(node) && !node.isTypeOnly && node.moduleSpecifier) return node.moduleSpecifier;
  return undefined;
}

export function scanSource(files) {
  const staticKeys = [];
  const inlineDefaults = [];
  const literals = new Set();
  const prefixes = new Set();
  // Per file: the literals and prefixes it names and the modules it imports statically.
  const modules = new Map();

  for (const file of files) {
    const text = readFileSync(file, 'utf8');
    const kind = file.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
    const sourceFile = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, kind);
    const rel = relative(webRoot, file).split(sep).join('/');
    const where = node => `${rel}:${sourceFile.getLineAndCharacterOfPosition(node.getStart(sourceFile)).line + 1}`;
    const record = { literals: new Set(), prefixes: new Set(), imports: new Set() };
    modules.set(file, record);

    const visit = node => {
      const literal = literalText(node);
      if (literal !== undefined) {
        literals.add(literal);
        record.literals.add(literal);
        if (/^[A-Za-z][\w-]*(\.[\w-]+)*\.$/.test(literal)) {
          prefixes.add(literal);
          record.prefixes.add(literal);
        }
      }
      if (ts.isTemplateExpression(node) && /^[A-Za-z][\w-]*\./.test(node.head.text)) {
        const head = node.head.text.slice(0, node.head.text.lastIndexOf('.') + 1);
        prefixes.add(head);
        record.prefixes.add(head);
      }
      const specifier = staticSpecifier(node);
      if (specifier && ts.isStringLiteral(specifier)) {
        const target = resolveImport(file, specifier.text);
        if (target) record.imports.add(target);
      }
      if (ts.isCallExpression(node) && isTranslateCall(node) && node.arguments.length > 0) {
        for (const key of literalKeys(node.arguments[0])) staticKeys.push({ key, at: where(node) });
        const second = node.arguments[1];
        if (second && literalKeys(second).length > 0) {
          inlineDefaults.push({ at: where(node), why: 'string second argument' });
        } else if (second && ts.isObjectLiteralExpression(second)) {
          const fallback = second.properties.find(prop => prop.name && propertyName(prop.name) === 'defaultValue');
          if (fallback && (!ts.isPropertyAssignment(fallback) || carriesText(fallback.initializer))) {
            inlineDefaults.push({ at: where(fallback), why: 'defaultValue option' });
          }
        }
      }
      if (ts.isPropertyAssignment(node) && /Key$/.test(propertyName(node.name) ?? '')) {
        for (const key of literalKeys(node.initializer)) staticKeys.push({ key, at: where(node), property: true });
      }
      if (ts.isJsxAttribute(node) && node.name.getText(sourceFile) === 'i18nKey' && node.initializer) {
        const init = ts.isJsxExpression(node.initializer) ? node.initializer.expression : node.initializer;
        for (const key of literalKeys(init)) staticKeys.push({ key, at: where(node) });
      }
      ts.forEachChild(node, visit);
    };
    visit(sourceFile);
  }
  return { staticKeys, inlineDefaults, literals, prefixes, modules };
}

function baseKey(key) {
  return key.replace(PLURAL_SUFFIX, '');
}

/** Every module reachable from `roots` through static imports. */
function staticClosure(roots, modules) {
  const seen = new Set();
  const stack = roots.filter(root => modules.has(root));
  while (stack.length > 0) {
    const file = stack.pop();
    if (seen.has(file)) continue;
    seen.add(file);
    for (const next of modules.get(file).imports) if (modules.has(next)) stack.push(next);
  }
  return seen;
}

/**
 * Checks (f) to (i): which keys the start-up path and the modules off it show, and whether the
 * English part that holds each of them comes with the module that shows it. `english` comes from
 * loadEnglish, `modules` from scanSource; `always` lists keys and prefixes that code a parser
 * cannot follow uses, counted as start-up uses.
 */
export function checkPlacement(english, modules, { roots = START_UP_ROOTS, always = [], relativeTo = webRoot } = {}) {
  const keys = [...english.all.keys()];
  const byBase = new Map();
  for (const key of keys) byBase.set(baseKey(key), [...(byBase.get(baseKey(key)) ?? []), key]);
  const under = new Map();
  const keysUnder = prefix => {
    if (!under.has(prefix)) under.set(prefix, keys.filter(key => key.startsWith(prefix)));
    return under.get(prefix);
  };
  const usedBy = new Map();
  // A literal names a key, or the base of its plural forms; a prefix names every key below it.
  const keysUsedBy = file => {
    if (usedBy.has(file)) return usedBy.get(file);
    const record = modules.get(file);
    const found = new Set();
    for (const literal of record.literals) {
      for (const key of byBase.get(literal) ?? []) found.add(key);
      if (english.all.has(literal)) found.add(literal);
    }
    for (const prefix of record.prefixes) for (const key of keysUnder(prefix)) found.add(key);
    usedBy.set(file, found);
    return found;
  };
  const rel = file => relative(relativeTo, file).split(sep).join('/');
  const partName = file => file.split(sep).join('/').split('/').pop();

  const startUp = staticClosure(roots, modules);
  const startUpKeys = new Set();
  for (const entry of always) for (const key of keysUnder(entry)) startUpKeys.add(key);
  for (const file of startUp) for (const key of keysUsedBy(file)) startUpKeys.add(key);

  const startUpUsesPart = [];
  const partOnStartUp = [];
  for (const file of [...startUp].sort()) {
    for (const key of keysUsedBy(file)) {
      if (english.partOf.has(key)) startUpUsesPart.push(`${rel(file)}  ${key} (en-surfaces/${english.partOf.get(key)})`);
    }
    for (const target of modules.get(file).imports) {
      if (english.parts.has(target)) partOnStartUp.push(`${rel(file)} imports en-surfaces/${partName(target)}`);
    }
  }

  const partImports = [];
  const shownLate = new Map();
  for (const [file, record] of [...modules].sort(([x], [y]) => x.localeCompare(y))) {
    if (startUp.has(file)) continue;
    const imported = new Set([...record.imports].filter(target => english.parts.has(target)).map(partName));
    const used = new Map();
    for (const key of keysUsedBy(file)) {
      if (!shownLate.has(key)) shownLate.set(key, file);
      const part = english.partOf.get(key);
      if (part && !used.has(part)) used.set(part, key);
    }
    for (const [part, key] of used) {
      if (!imported.has(part)) partImports.push(`${rel(file)} uses ${key} but does not import en-surfaces/${part}`);
    }
    for (const part of imported) {
      if (!used.has(part)) partImports.push(`${rel(file)} imports en-surfaces/${part} but uses none of its keys`);
    }
  }

  const startUpKeyOnlyLate = [];
  for (const key of english.startUp.keys()) {
    const group = key.split('.')[0];
    if (startUpKeys.has(key) || SHARED_GROUPS.has(group) || !shownLate.has(key)) continue;
    startUpKeyOnlyLate.push(`${key} (shown by ${rel(shownLate.get(key))}): move it to en-surfaces/${group}.ts`);
  }
  return { startUpUsesPart, partOnStartUp, partImports, startUpKeyOnlyLate };
}

export function lint() {
  const english = loadEnglish();
  const en = english.all;
  const es = flatten(loadLocale(join(localeDir, 'es.ts')));
  const enBases = new Set([...en.keys()].map(baseKey));
  const sections = new Set([...en.keys()].map(key => key.split('.')[0]));
  const scan = scanSource(sourceFiles());
  const configured = JSON.parse(readFileSync(join(webRoot, 'scripts', 'i18n-dynamic-prefixes.json'), 'utf8'));
  const { startUpUsesPart, partOnStartUp, partImports, startUpKeyOnlyLate } = checkPlacement(
    english, scan.modules, { always: configured.prefixes },
  );

  const onlyIn = (from, to) => [...from.keys()].filter(key => !to.has(key));
  const problems = {
    onlyInEn: onlyIn(en, es),
    onlyInEs: onlyIn(es, en),
    legacyPlural: [...new Set([...en.keys(), ...es.keys()])].filter(key => key.endsWith('_plural')),
    missing: scan.staticKeys.filter(({ key, property }) => {
      if (!KEY_SHAPE.test(key)) return !property;
      // *Key properties also carry storage and API keys; only dotted values in a locale section are i18n keys.
      if (property && !sections.has(key.split('.')[0])) return false;
      return !en.has(key) && !enBases.has(key);
    }),
    inlineDefaults: scan.inlineDefaults,
    startUpUsesPart,
    partOnStartUp,
    partImports,
    startUpKeyOnlyLate,
    partLayout: english.problems,
  };

  const prefixes = [...scan.prefixes, ...configured.prefixes];
  const unused = [...en.keys()].filter(key => {
    if (scan.literals.has(key) || scan.literals.has(baseKey(key))) return false;
    return !prefixes.some(prefix => key.startsWith(prefix));
  });
  return { problems, unused, prefixes };
}

function main() {
  const { problems, unused } = lint();
  if (process.argv.includes('--unused')) {
    for (const key of unused) console.log(key);
    console.error(`${unused.length} en keys are referenced nowhere and sit under no dynamic prefix.`);
    return 0;
  }
  const sectionsOut = [
    ['(a) keys only in English', problems.onlyInEn],
    ['(a) keys only in es.ts', problems.onlyInEs],
    ['(b) keys with the _plural suffix (use _one / _other)', problems.legacyPlural],
    ['(c) keys used in source but not defined in English', problems.missing.map(({ key, at }) => `${at}  ${key}`)],
    ['(d) t() calls with inline English', problems.inlineDefaults.map(({ at, why }) => `${at}  ${why}`)],
    ['(f) start-up code uses a key of a surface part (move the key to en.ts)', problems.startUpUsesPart],
    ['(g) a surface part is imported on the start-up path', problems.partOnStartUp],
    ['(h) part imports that do not match the keys a module uses (a module imports the parts it shows)', problems.partImports],
    ['(i) start-up keys that only surfaces loaded on first use show', problems.startUpKeyOnlyLate],
    ['(j) English parts', problems.partLayout],
  ];
  let failures = 0;
  for (const [title, items] of sectionsOut) {
    if (items.length === 0) continue;
    failures += items.length;
    console.error(`${title}: ${items.length}`);
    for (const item of items) console.error(`  ${item}`);
  }
  if (failures > 0) {
    console.error(`i18n lint: ${failures} problem(s).`);
    return 1;
  }
  console.log('i18n lint: ok');
  return 0;
}

if (startedDirectly(import.meta.url)) {
  process.exitCode = main();
}
