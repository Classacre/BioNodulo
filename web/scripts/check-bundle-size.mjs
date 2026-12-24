#!/usr/bin/env node
// Checks the built editor (dist/) for what it loads before the canvas is ready.
//
//   npm run build && node scripts/check-bundle-size.mjs
//
// The start-up graph is the entry script of dist/index.html, the App chunk the
// entry loads, and every chunk either of them imports statically: the browser
// fetches all of it before the editor can draw. The check fails when
//   (a) a library that only some sessions need (FORBIDDEN_CHUNKS) is in that graph,
//       or a part of the editor that loads on first use (LAZY_CHUNKS) has no
//       chunk of its own or is in that graph,
//   (b) the graph's JavaScript is larger than BUDGET_BYTES, or
//   (c) index.html or a stylesheet it links asks another origin for something,
//       other than a connection hint (preconnect, dns-prefetch) to ALLOWED_ORIGINS.
//       Such a request holds back the first paint; the web fonts are requested
//       from script once the first render is scheduled (main.tsx).
import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { gzipSync } from 'node:zlib';
import { startedDirectly } from './started-directly.mjs';

// Chunks named in vite.config.ts manualChunks (or after the package a dynamic
// import loads) that must stay out of the start-up graph: zod comes only with
// the MCP Apps SDK of an MCP-app page, clerk only with a cloud sign-in, yjs
// only with a collaboration session, fuse (typo matching) only with the first
// node search.
export const FORBIDDEN_CHUNKS = ['zod', 'clerk', 'yjs', 'fuse'];

// Parts of the editor that load on first use, by the module their dynamic
// import names. One that start-up code imports statically again moves into the
// App chunk and leaves no chunk for FORBIDDEN_CHUNKS to find, so its own chunk
// must exist and stay out of the start-up graph.
export const LAZY_CHUNKS = ['WorkspaceFilePicker', 'NodeLogsPopover', 'bundledTemplates', 'nodeSearches'];

// The measured start-up graph (1,095.7 kB on 2026-12-24, on top of commit
// 1cc27e5b, once the rows and texts of the Settings panel and the cloud
// transport of the MCP app had left it), rounded up to a whole kB, plus a
// reserve of 10 kB. The reserve is for the editor changes that were still to
// come at that time: sample sheets, loops and validation, saving in a shared
// workflow, cloud runs from the desktop and its local execution. A change
// reports how much of it it used and which modules the list above the total
// names. Do not raise the number, and write startup-modules.json anew only
// together with it. A new surface keeps its code (dynamic import) and its
// English strings (i18n/locales/en-surfaces/, see docs/development.md) off this
// graph.
export const BUDGET_BYTES = 1_106 * 1024;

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

/** One problem per name in `names` that has no chunk of its own among `files`, or whose chunk is in the start-up graph. */
export function lazyChunkProblems(files, graphFiles, names = LAZY_CHUNKS) {
  const chunks = [...files].filter(file => file.endsWith('.js'));
  const graph = new Set(graphFiles);
  const problems = [];
  for (const name of names) {
    const own = chunks.filter(file => chunkName(file) === name);
    const loaded = own.find(file => graph.has(file));
    if (!own.length) problems.push(`${name} has no chunk of its own: something on the start-up path imports it statically`);
    else if (loaded) problems.push(`${loaded} is loaded at start-up; it must be loaded on first use`);
  }
  return problems;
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

if (startedDirectly(import.meta.url)) {
  const distDir = join(dirname(fileURLToPath(import.meta.url)), '..', 'dist');
  const { problems, graph, total } = checkBundle(distDir);
  problems.push(...lazyChunkProblems(readdirSync(join(distDir, 'assets')), graph.map(item => item.file)));
  for (const { file, bytes, gzip } of [...graph].sort((a, b) => b.bytes - a.bytes)) {
    console.log(`${kB(bytes).padStart(10)} ${kB(gzip).padStart(10)} gzip  ${file}`);
  }
  // Which modules made it so. A list, not a check: nothing here changes the exit code.
  try {
    const { growthReport } = await import('./startup-modules.mjs');
    for (const line of await growthReport()) console.log(line);
  } catch (error) {
    console.log(`No list of start-up modules: ${String(error?.message ?? error).split('\n')[0]}`);
  }
  console.log(`Start-up JavaScript: ${kB(total)} of ${kB(BUDGET_BYTES)}, ${kB(BUDGET_BYTES - total)} left`);
  for (const problem of problems) console.error(`FAIL ${problem}`);
  process.exitCode = problems.length ? 1 : 0;
}
