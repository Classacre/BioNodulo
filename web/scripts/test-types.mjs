/**
 * Fail when the type errors in the tests grow. `tsc` for the build leaves out
 * the unit tests and the browser specs, so a fixture could drift from the
 * types it stands for without anyone noticing. They hold errors from before
 * this check: the number in .test-types-baseline, which may only go down.
 *
 *   npm run typecheck:tests                 check against the baseline
 *   npm run typecheck:tests -- --update     lower the baseline to the count
 */
import { spawnSync } from 'node:child_process';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { startedDirectly } from './started-directly.mjs';

const web = join(dirname(fileURLToPath(import.meta.url)), '..');
const baselineFile = join(web, '.test-types-baseline');

/**
 * What a run of the compiler says.
 * @param {number | null} status its exit code, null when it was stopped
 * @param {string} output
 * @returns {{ count: number, files: [string, number][] } | { broken: string }} the errors and the files that hold
 *   them, most errors first, or why the run tells nothing
 */
export function readReport(status, output) {
  const lines = output.split(/\r?\n/).filter(line => line.includes('error TS'));
  /** @type {Map<string, number>} */
  const files = new Map();
  let typeErrors = 0;
  for (const line of lines) {
    const found = /^(.+?)\(\d+,\d+\): error TS(\d+):/.exec(line);
    // A configuration it cannot read, an unknown option: nothing was checked.
    if (!found) return { broken: line };
    files.set(found[1], (files.get(found[1]) ?? 0) + 1);
    if (!/^(1|8|17)\d{3}$/.test(found[2])) typeErrors += 1;
  }
  if (status === 0 && lines.length === 0) return { count: 0, files: [] };
  // 1 and 2 are the compiler's codes for a finished run with errors.
  if ((status !== 1 && status !== 2) || lines.length === 0) return { broken: `the compiler ended with ${status ?? 'a signal'}` };
  // Where a file cannot be parsed, tsc reports that alone and checks no type.
  if (typeErrors === 0) return { broken: `no type was checked because of a syntax error: ${lines[0]}` };
  return { count: lines.length, files: [...files].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])) };
}

/**
 * @param {ReturnType<typeof readReport>} report
 * @param {number} baseline
 * @returns {{ ok: boolean, message: string }}
 */
export function judge(report, baseline) {
  if ('broken' in report) return { ok: false, message: `The tests were not type-checked: ${report.broken}` };
  const { count, files } = report;
  if (count > baseline) {
    const worst = files.slice(0, 10).map(([file, errors]) => `  ${errors}  ${file}`);
    return {
      ok: false,
      message: [
        `Type errors in the tests grew from ${baseline} to ${count}. Fix the new ones; the files with the most errors:`,
        ...worst,
        'All of them: npx tsc -p tsconfig.test.json',
      ].join('\n'),
    };
  }
  if (count < baseline) {
    return { ok: true, message: `Type errors in the tests fell from ${baseline} to ${count}. Keep that: npm run typecheck:tests -- --update` };
  }
  return { ok: true, message: `Type errors in the tests steady at ${count}.` };
}

/** @param {string} text */
export function readBaseline(text) {
  const line = text.split(/\r?\n/).find(entry => entry.trim() && !entry.startsWith('#'))?.trim() ?? '';
  if (!/^\d+$/.test(line)) throw new Error('.test-types-baseline holds no number');
  return Number(line);
}

function main() {
  const compiler = createRequire(import.meta.url).resolve('typescript/bin/tsc');
  const { status, stdout, stderr } = spawnSync(
    process.execPath,
    [compiler, '-p', 'tsconfig.test.json', '--pretty', 'false'],
    { cwd: web, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 },
  );
  const report = readReport(status, `${stdout}${stderr}`);
  const known = existsSync(baselineFile);
  const update = process.argv.includes('--update');
  if (!known && !update) throw new Error('.test-types-baseline is missing');
  // Without a baseline any count is the first one.
  const baseline = known ? readBaseline(readFileSync(baselineFile, 'utf8')) : Infinity;
  const { ok, message } = judge(report, baseline);
  if (ok && update && 'count' in report && report.count < baseline) {
    writeFileSync(baselineFile, `# Type errors tolerated in the tests by scripts/test-types.mjs.
# The number only goes down: fix errors and run it with --update, never raise it.
${report.count}
`);
    console.log(`Baseline set to ${report.count}.`);
    return;
  }
  console[ok ? 'log' : 'error'](message);
  if (!ok) {
    if ('broken' in report) console.error(`${stdout}${stderr}`.trim().slice(-2000));
    process.exitCode = 1;
  }
}

if (startedDirectly(import.meta.url)) main();
