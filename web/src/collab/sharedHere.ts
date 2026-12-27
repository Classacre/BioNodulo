// The workflows of this computer that this browser made a session link for and
// that no stop has ended yet, with their names. Neither the tab of a workflow
// nor the page has to be there any more when the person stops collaboration,
// and until then the app goes on letting people in. The windows of this
// browser share the list, as they share the app: a stop ends all of it.

import { logError } from '../state/logging';

const KEY = 'bionodulo.collab.sharedHere.v1';
/** As many as one request to end sessions may name, less the tabs that are open. */
const MAX = 100;

/** Name by workflow id, the one shared last at the end. */
export function sharedHere(): Map<string, string> {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(KEY) ?? '[]');
    return new Map((Array.isArray(stored) ? stored : []).filter((entry): entry is [string, string] => (
      Array.isArray(entry) && typeof entry[0] === 'string' && typeof entry[1] === 'string'
    )));
  } catch {
    return new Map();
  }
}

function store(shared: ReadonlyMap<string, string>): void {
  try {
    if (shared.size === 0) localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, JSON.stringify([...shared].slice(-MAX)));
  } catch (err) {
    logError('collab.sharedHere', err);
  }
}

export function noteShared(id: string, name: string): void {
  const shared = sharedHere();
  shared.delete(id);
  store(shared.set(id, name));
}

export function noteEnded(ids: Iterable<string>): void {
  const shared = sharedHere();
  for (const id of ids) shared.delete(id);
  store(shared);
}
