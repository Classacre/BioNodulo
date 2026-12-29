// One way to show when something happened in a run and how long it took, used
// by the console, the node log popover, the runs drawer and the run toasts.
// Run timestamps are UTC ISO strings; people read them in their own time zone.

const clockFormats = new Map<string, Intl.DateTimeFormat>();
const dateFormats = new Map<string, Intl.DateTimeFormat>();
const numberFormats = new Map<string, Intl.NumberFormat>();

// Console views format thousands of lines; building a formatter is the
// expensive part, so keep one per locale.
function cached<T>(cache: Map<string, T>, locale: string | undefined, create: () => T): T {
  const key = locale ?? '';
  let value = cache.get(key);
  if (!value) {
    value = create();
    cache.set(key, value);
  }
  return value;
}

function parse(timestamp: string | number | Date | undefined | null): Date | null {
  if (timestamp === undefined || timestamp === null || timestamp === '') return null;
  const date = timestamp instanceof Date ? timestamp : new Date(timestamp);
  return Number.isFinite(date.getTime()) ? date : null;
}

export const CLOCK_PLACEHOLDER = '--:--:--';

/** Local time of day with seconds, in the locale's own format ("9:58:38 AM", "9:58:38"). */
export function formatClock(timestamp: string | number | Date | undefined | null, locale?: string): string {
  const date = parse(timestamp);
  if (!date) return CLOCK_PLACEHOLDER;
  return cached(clockFormats, locale, () => new Intl.DateTimeFormat(locale, {
    hour: 'numeric', minute: '2-digit', second: '2-digit',
  })).format(date);
}

/** Local date followed by the same clock as formatClock, for lists that span days. */
export function formatDateClock(timestamp: string | number | Date | undefined | null, locale?: string): string {
  const date = parse(timestamp);
  if (!date) return CLOCK_PLACEHOLDER;
  const day = cached(dateFormats, locale, () => new Intl.DateTimeFormat(locale, { dateStyle: 'medium' })).format(date);
  return `${day} ${formatClock(date, locale)}`;
}

/**
 * A run or step duration: "< 0.1 s", "0.4 s" and "9.8 s" below ten seconds,
 * then "12 s", "3 min 05 s" and "1 h 12 min". Negative or unknown durations
 * read as the shortest.
 */
export function formatDuration(ms: number, locale?: string): string {
  const safe = Number.isFinite(ms) && ms > 0 ? ms : 0;
  if (safe < 10_000) {
    const tenths = cached(numberFormats, locale, () => new Intl.NumberFormat(locale, {
      minimumFractionDigits: 1, maximumFractionDigits: 1,
    }));
    // In-process steps finish in milliseconds; "0.0 s" would read as nothing ran.
    if (safe < 100) return `< ${tenths.format(0.1)} s`;
    return `${tenths.format(Math.floor(safe / 100) / 10)} s`;
  }
  const totalSeconds = Math.floor(safe / 1000);
  if (totalSeconds < 60) return `${totalSeconds} s`;
  const totalMinutes = Math.floor(totalSeconds / 60);
  if (totalMinutes < 60) return `${totalMinutes} min ${String(totalSeconds % 60).padStart(2, '0')} s`;
  return `${Math.floor(totalMinutes / 60)} h ${totalMinutes % 60} min`;
}

/** Elapsed time on a running node's header: "0:07", "12:30", "1:02:09". */
export function formatElapsed(ms: number): string {
  const totalSeconds = Math.floor((Number.isFinite(ms) && ms > 0 ? ms : 0) / 1000);
  const seconds = String(totalSeconds % 60).padStart(2, '0');
  const totalMinutes = Math.floor(totalSeconds / 60);
  if (totalMinutes < 60) return `${totalMinutes}:${seconds}`;
  return `${Math.floor(totalMinutes / 60)}:${String(totalMinutes % 60).padStart(2, '0')}:${seconds}`;
}
