// What a write of this computer's workflows brings into the audit log is on its
// way when the write is done. What is logged right behind it (a run, a restored
// version) waits for that, so that the log has both in the order they were done.

/** Nobody waits longer than this for the log. */
const LOG_WAIT_MS = 500;

let latest: Promise<void> | undefined;

/** The entries of the newest write, as a promise of them. */
export function noteEntries(written: Promise<void>): void {
  latest = written;
}

/** Resolves once the entries of the newest write so far are in the log, or after half a second. */
export async function untilLogged(): Promise<void> {
  if (latest) await Promise.race([latest, new Promise(done => { setTimeout(done, LOG_WAIT_MS); })]);
}
