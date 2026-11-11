#!/usr/bin/env node
// Checks the locale files against each other and against the source that uses them.
//
//   node scripts/i18n-lint.mjs            fails on (a) to (d)
//   node scripts/i18n-lint.mjs --unused   prints (e) and always exits 0
//
// (a) a key present in only one locale
// (b) a key ending in _plural (i18next 21+ ignores that suffix; use _one / _other)
// (c) a static key used in source (t('a.b'), i18nKey / *Key: 'a.b') that en does not define
// (d) a t() call (also i18n.t, tRef.current, translate) that carries its own English, as a defaultValue option or a string second argument
//     (a defaultValue computed from data, such as a custom palette's name, is allowed)
// (e) en keys that no source file names and that sit under no dynamic prefix
//
// Dynamic prefixes are the static heads of template-literal keys and string literals ending in
// a dot, plus scripts/i18n-dynamic-prefixes.json for keys built in ways a parser cannot follow.
import { readFileSync, readdirSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join, relative, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const ts = require('typescript');

const webRoot = join(dirname(fileURLToPath(import.meta.url)), '..');
const srcRoot = join(webRoot, 'src');
const localeDir = join(srcRoot, 'i18n', 'locales');

const PLURAL_SUFFIX = /_(zero|one|two|few|many|other)$/;
const KEY_SHAPE = /^[A-Za-z][\w-]*(\.[\w-]+)+$/;
// translate is the name helpers give a t they receive as a parameter (timeAgo in the collab panels).
const TRANSLATE_CALLEES = new Set(['t', 'tr', 'translate']);

export function loadLocale(file) {
  const source = readFileSync(file, 'utf8');
  const { outputText } = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  });
  const module = { exports: {} };
  new Function('exports', 'module', 'require', outputText)(module.exports, module, require);
  return module.exports.default;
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

export function scanSource(files) {
  const staticKeys = [];
  const inlineDefaults = [];
  const literals = new Set();
  const prefixes = new Set();

  for (const file of files) {
    const text = readFileSync(file, 'utf8');
    const kind = file.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
    const sourceFile = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, kind);
    const rel = relative(webRoot, file).split(sep).join('/');
    const where = node => `${rel}:${sourceFile.getLineAndCharacterOfPosition(node.getStart(sourceFile)).line + 1}`;

    const visit = node => {
      const literal = literalText(node);
      if (literal !== undefined) {
        literals.add(literal);
        if (/^[A-Za-z][\w-]*(\.[\w-]+)*\.$/.test(literal)) prefixes.add(literal);
      }
      if (ts.isTemplateExpression(node) && /^[A-Za-z][\w-]*\./.test(node.head.text)) {
        prefixes.add(node.head.text.slice(0, node.head.text.lastIndexOf('.') + 1));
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
  return { staticKeys, inlineDefaults, literals, prefixes };
}

function baseKey(key) {
  return key.replace(PLURAL_SUFFIX, '');
}

export function lint() {
  const en = flatten(loadLocale(join(localeDir, 'en.ts')));
  const es = flatten(loadLocale(join(localeDir, 'es.ts')));
  const enBases = new Set([...en.keys()].map(baseKey));
  const sections = new Set([...en.keys()].map(key => key.split('.')[0]));
  const scan = scanSource(sourceFiles());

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
  };

  const configured = JSON.parse(readFileSync(join(webRoot, 'scripts', 'i18n-dynamic-prefixes.json'), 'utf8'));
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
    ['(a) keys only in en.ts', problems.onlyInEn],
    ['(a) keys only in es.ts', problems.onlyInEs],
    ['(b) keys with the _plural suffix (use _one / _other)', problems.legacyPlural],
    ['(c) keys used in source but not defined in en.ts', problems.missing.map(({ key, at }) => `${at}  ${key}`)],
    ['(d) t() calls with inline English', problems.inlineDefaults.map(({ at, why }) => `${at}  ${why}`)],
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

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  process.exitCode = main();
}
