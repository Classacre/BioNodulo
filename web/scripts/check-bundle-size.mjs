#!/usr/bin/env node
// Checks the built editor (dist/) for what it loads before the canvas is ready.
//
//   npm run build && node scripts/check-bundle-size.mjs
//
// The start-up graph is the entry script of dist/index.html, the App chunk the
// entry loads, and every chunk either of them imports statically: the browser
// fetches all of it before the editor can draw. The check fails when
//   (a) a library that only some sessions need (FORBIDDEN_CHUNKS) is in that graph,
//   (b) the graph's JavaScript is larger than BUDGET_BYTES, or
//   (c) index.html or a stylesheet it links asks another origin for something,
//       other than a connection hint (preconnect, dns-prefetch) to ALLOWED_ORIGINS.
//       Such a request holds back the first paint; the web fonts are requested
//       from script once the first render is scheduled (main.tsx).
import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { gzipSync } from 'node:zlib';

// Chunks named in vite.config.ts manualChunks (or after the package a dynamic
// import loads) that must stay out of the start-up graph: zod comes only with
// the MCP Apps SDK of an MCP-app page, clerk only with a cloud sign-in, yjs
// only with a collaboration session.
export const FORBIDDEN_CHUNKS = ['zod', 'clerk', 'yjs'];

// The measured start-up graph after the English strings of surfaces loaded on
// first use left it (1,151.1 kB), rounded up to the next 10 kB, plus 10 kB.
// Raise it only for code the first paint really needs. A new surface keeps its
// code (dynamic import) and its English strings (i18n/locales/en-surfaces/, see
// docs/development.md) off this graph.
export const BUDGET_BYTES = 1_170 * 1024;

// The web fonts' origins: index.html may hint a connection to them.
export const ALLOWED_ORIGINS = ['https://fonts.googleapis.com', 'https://fonts.gstatic.com'];

const CONNECTION_HINTS = new Set(['preconnect', 'dns-prefetch']);

/** The relative chunk files a chunk imports statically (import ... from "./x.js", import "./x.js", export ... from "./x.js"). */
export function staticImports(code) {
  const found = new Set();
  for (const match of code.matchAll(/(?:^|[;}\s])(?:import|export)\s*(?:[\w$*{}\s,]*?\bfrom\s*)?["']\.\/([^"']+\.js)["']/g)) {
    found.add(match[1]);
  }
  return [...found];
}

/** Every chunk reachable from `roots` through static imports. */
export function staticClosure(roots, importsOf) {
  const seen = new Set();
  const visit = file => {
    if (seen.has(file)) return;
    seen.add(file);
    for (const next of importsOf(file)) visit(next);
  };
  roots.forEach(visit);
  return seen;
}

/** The name Vite gave a chunk file: "zod" for "zod-B46s62SX.js". */
export function chunkName(file) {
  return file.replace(/-[\w-]{8}\.js$/, '');
}

function attributes(tag) {
  const out = {};
  for (const match of tag.matchAll(/([\w-]+)(?:\s*=\s*"([^"]*)"|\s*=\s*'([^']*)')?/g)) {
    out[match[1].toLowerCase()] = match[2] ?? match[3] ?? '';
  }
  return out;
}

/** Problems with requests index.html (and the stylesheets it links) make to other origins. */
export function externalRequestProblems(html, stylesheets) {
  const problems = [];
  for (const [tag] of html.matchAll(/<(?:script|link|img|iframe|source)\b[^>]*>/gi)) {
    const attrs = attributes(tag);
    const url = attrs.src ?? attrs.href;
    if (!url || !/^(?:https?:)?\/\//i.test(url)) continue;
    const origin = new URL(url, 'https://editor.invalid').origin;
    const rel = (attrs.rel ?? '').toLowerCase();
    if (CONNECTION_HINTS.has(rel) && ALLOWED_ORIGINS.includes(origin)) continue;
    problems.push(`index.html requests ${url} (${tag.slice(0, 60)}...)`);
  }
  for (const [file, css] of stylesheets) {
    for (const match of css.matchAll(/@import\s+(?:url\()?\s*["']?((?:https?:)?\/\/[^"')\s]+)/gi)) {
      problems.push(`${file} imports ${match[1]}`);
    }
  }
  return problems;
}

export function checkBundle(distDir) {
  const assets = join(distDir, 'assets');
  const html = readFileSync(join(distDir, 'index.html'), 'utf8');
  const files = new Set(readdirSync(assets));
  const code = new Map();
  const read = file => {
    if (!code.has(file)) code.set(file, files.has(file) ? readFileSync(join(assets, file), 'utf8') : '');
    return code.get(file);
  };

  const problems = [];
  const entry = html.match(/<script\b[^>]*\btype="module"[^>]*\bsrc="\.\/assets\/([^"]+\.js)"/)?.[1];
  if (!entry || !files.has(entry)) {
    return { problems: ['dist/index.html names no entry script in assets/'], graph: [], total: 0 };
  }
  const app = [...files].find(file => file.endsWith('.js') && chunkName(file) === 'App');
  if (!app) problems.push('no App chunk in dist/assets');
  const importsOf = file => staticImports(read(file)).filter(next => files.has(next));
  const graph = [...staticClosure(app ? [entry, app] : [entry], importsOf)].sort();

  for (const file of graph) {
    if (FORBIDDEN_CHUNKS.includes(chunkName(file))) {
      problems.push(`${file} is loaded at start-up; it must be imported only where it is needed`);
    }
  }
  const sizes = graph.map(file => {
    const bytes = Buffer.byteLength(read(file));
    return { file, bytes, gzip: gzipSync(read(file)).length };
  });
  const total = sizes.reduce((sum, item) => sum + item.bytes, 0);
  if (total > BUDGET_BYTES) {
    problems.push(`start-up JavaScript is ${kB(total)}, over the budget of ${kB(BUDGET_BYTES)}`);
  }

  const stylesheets = [...html.matchAll(/<link\b[^>]*\bhref="\.\/assets\/([^"]+\.css)"/g)]
    .map(match => match[1])
    .filter(file => files.has(file))
    .map(file => [file, readFileSync(join(assets, file), 'utf8')]);
  problems.push(...externalRequestProblems(html, stylesheets));
  return { problems, graph: sizes, total };
}

function kB(bytes) {
  return `${(bytes / 1024).toFixed(1)} kB`;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const distDir = join(dirname(fileURLToPath(import.meta.url)), '..', 'dist');
  const { problems, graph, total } = checkBundle(distDir);
  for (const { file, bytes, gzip } of [...graph].sort((a, b) => b.bytes - a.bytes)) {
    console.log(`${kB(bytes).padStart(10)} ${kB(gzip).padStart(10)} gzip  ${file}`);
  }
  console.log(`Start-up JavaScript: ${kB(total)} of ${kB(BUDGET_BYTES)}`);
  for (const problem of problems) console.error(`FAIL ${problem}`);
  process.exitCode = problems.length ? 1 : 0;
}
