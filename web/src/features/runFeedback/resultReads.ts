// The reads for what stands on the steps: the start of a table or a text, and
// the pictures of a cloud run. Two at a time, only for steps in sight, and each
// once for a run and a file. Loaded with the results of a run.
import { useMemo, useSyncExternalStore } from 'react';
import { getMcpRuntime } from '../../mcp/runtime';
import type { PreviewHead } from '../../utils/fileHead';

/** Read at the same time. */
const AT_ONCE = 2;
/** A part of a file, or a picture of 2 MB at most: one that takes longer than this does not come any more. */
const TIME_LIMIT_MS = 60_000;
/** The waits before one that was refused for now is asked for again, where the answer names none. */
const WAITS_MS = [3_000, 10_000, 30_000];
/** The website counts requests by the minute, so no refusal lasts longer. */
const LONGEST_WAIT_MS = 60_000;
/** Kept of the runs on this computer. Each is a few rows or lines. */
const KEPT = 500;

export interface ResultRead {
  /** The address of a picture, good in this page. */
  url?: string;
  head?: PreviewHead;
  /** The file is there and holds nothing. */
  empty?: boolean;
  /** Nobody can show it, or not from here: its name is all there is. */
  nameOnly?: boolean;
  /** A page that is none of the engine's own. */
  page?: boolean;
  /** A picture that is larger than what may travel. */
  tooLarge?: boolean;
  /** It could not be read, and why where that is known. */
  failed?: string;
}

export interface ResultSource {
  /** Names the person, the run and the file: another one is read anew. */
  key: string;
  read: (signal: AbortSignal) => Promise<ResultRead>;
  /** It belongs to a cloud run: who shows that run says when it goes (forgetReads). */
  cloud?: boolean;
}

interface Wish {
  source: ResultSource;
  /** How many steps want it: a preview step shows the pictures of the step before it. */
  wanted: number;
}

const settled = new Map<string, { read: ResultRead; cloud: boolean }>();
const waiting = new Map<string, Wish>();
const reading = new Map<string, { controller: AbortController; cloud: boolean }>();
const listeners = new Set<() => void>();
const changed = () => listeners.forEach(listener => listener());

function drop(key: string): void {
  const url = settled.get(key)?.read.url;
  if (url?.startsWith('blob:')) URL.revokeObjectURL(url);
  settled.delete(key);
}

function settle(key: string, controller: AbortController, read: ResultRead, cloud: boolean): void {
  if (reading.get(key)?.controller !== controller) {
    // Nobody waits for the picture of one that was given up.
    if (read.url?.startsWith('blob:')) URL.revokeObjectURL(read.url);
    return;
  }
  reading.delete(key);
  settled.set(key, { read, cloud });
  for (const [oldest, entry] of settled) {
    if (settled.size <= KEPT) break;
    if (!entry.cloud) drop(oldest);
  }
  changed();
  readNext();
}

/**
 * How long to wait after this failure, or null when asking again changes nothing: too many requests, or a store that
 * is busy, goes by. A chat that shows the editor passes on no status where it or the website refuses a request.
 */
function waitAfter(error: unknown, failures: number): number | null {
  const { status, retryAfterMs } = error as { status?: number; retryAfterMs?: number };
  const passes = status === undefined ? getMcpRuntime() !== undefined : status === 429 || status === 503;
  return passes && failures < WAITS_MS.length ? Math.min(retryAfterMs ?? WAITS_MS[failures], LONGEST_WAIT_MS) : null;
}

function readNext(): void {
  for (const [key, { source }] of waiting) {
    if (reading.size >= AT_ONCE) return;
    waiting.delete(key);
    const controller = new AbortController();
    const cloud = source.cloud === true;
    reading.set(key, { controller, cloud });
    const attempt = (failures: number) => {
      const timer = setTimeout(() => {
        settle(key, controller, { failed: '' }, cloud);
        controller.abort();
      }, TIME_LIMIT_MS);
      source.read(controller.signal).then(read => settle(key, controller, read, cloud), (error: unknown) => {
        const wait = waitAfter(error, failures);
        if (wait === null) settle(key, controller, { failed: error instanceof Error ? error.message : '' }, cloud);
        // It keeps its turn meanwhile: the others would be refused like it.
        else setTimeout(() => { if (reading.get(key)?.controller === controller) attempt(failures + 1); }, wait);
      }).finally(() => clearTimeout(timer));
    };
    attempt(0);
  }
}

/** Gives up and forgets what was read or is to be read of cloud runs, but for these keys. */
export function forgetReads(present: ReadonlySet<string>): void {
  const gone = (key: string, cloud: boolean | undefined) => cloud && !present.has(key);
  for (const [key, { cloud }] of [...settled]) if (gone(key, cloud)) drop(key);
  for (const [key, { source }] of [...waiting]) if (gone(key, source.cloud)) waiting.delete(key);
  for (const [key, { controller, cloud }] of [...reading]) {
    if (!gone(key, cloud)) continue;
    reading.delete(key);
    controller.abort();
  }
  readNext();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export interface ResultReading {
  /** Undefined until it is there. */
  read: ResultRead | undefined;
  /** Asks for it; the returned function takes that back while it still waits its turn. */
  want: () => () => void;
  /** Asks again for one that could not be read. */
  again: () => void;
}

/** `source` may be a new object with every drawing: its key tells it. Null where nothing is read. */
export function useResultRead(source: ResultSource | null): ResultReading {
  const key = source?.key ?? '';
  const read = useSyncExternalStore(subscribe, () => settled.get(key)?.read);
  const calls = useMemo(() => {
    const want = () => {
      if (!source || settled.has(key) || reading.has(key)) return () => {};
      const wish = waiting.get(key) ?? { source, wanted: 0 };
      wish.wanted += 1;
      waiting.set(key, wish);
      readNext();
      return () => {
        wish.wanted -= 1;
        if (wish.wanted === 0 && waiting.get(key) === wish) waiting.delete(key);
      };
    };
    const again = () => {
      drop(key);
      changed();
      want();
    };
    return { want, again };
    // The key says all that a source is.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return { read, ...calls };
}
