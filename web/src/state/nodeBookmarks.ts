// Per-user node bookmarks. Lets users star nodes from the palette and
// surface them in a dedicated "Bookmarks" section at the top of the
// NodeLibraryPanel — saves the "where was that node again?" cost on
// repeatedly-used workflows.
//
// We keep this separate from useNodeUsageStats (auto-tracked frequency)
// because:
//   - bookmarks are an explicit user signal, not derived
//   - users may want a niche node visible even if they've only used it
//     once, or hide a frequently-used node they don't actually like
// The two stores compose in the palette: Bookmarks first, then Most Used,
// then the regular categorised tree.

const STORAGE_KEY = 'bionodulo.nodeBookmarks';

type Listener = () => void;
const listeners = new Set<Listener>();

// The parsed set, kept with the text it was parsed from. A read costs one
// storage lookup and no parse while the stored text is unchanged, and a write
// by another tab or a cleared storage is still picked up.
let cached: { raw: string | null; ids: ReadonlySet<string> } | null = null;

function readSet(): ReadonlySet<string> {
  if (typeof localStorage === 'undefined') return new Set();
  let raw: string | null;
  try {
    raw = localStorage.getItem(STORAGE_KEY);
  } catch {
    return new Set();
  }
  if (cached && cached.raw === raw) return cached.ids;
  cached = { raw, ids: parseSet(raw) };
  return cached.ids;
}

function parseSet(raw: string | null): Set<string> {
  if (!raw) return new Set();
  try {
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) return new Set();
    return new Set(parsed.filter((value): value is string => typeof value === 'string'));
  } catch {
    return new Set();
  }
}

function writeSet(set: Set<string>): void {
  if (typeof localStorage === 'undefined') return;
  try {
    const raw = JSON.stringify(Array.from(set));
    localStorage.setItem(STORAGE_KEY, raw);
    cached = { raw, ids: set };
  } catch {
    /* quota; bookmarks aren't critical */
  }
  listeners.forEach(listener => listener());
}

/** The bookmarked node types. Read it once per render, not once per row. */
export function bookmarkedNodeIds(): ReadonlySet<string> {
  return readSet();
}

export function toggleNodeBookmark(type: string): boolean {
  const set = new Set(readSet());
  const next = !set.has(type);
  if (next) set.add(type);
  else set.delete(type);
  writeSet(set);
  return next;
}

function onStorage(event: StorageEvent): void {
  if (event.key === STORAGE_KEY || event.key === null) listeners.forEach(listener => listener());
}

/** Called after a bookmark changes here or in another tab. */
export function subscribeNodeBookmarks(listener: Listener): () => void {
  if (listeners.size === 0 && typeof window !== 'undefined') window.addEventListener('storage', onStorage);
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0 && typeof window !== 'undefined') window.removeEventListener('storage', onStorage);
  };
}
