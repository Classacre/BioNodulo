import { atom } from 'jotai';
import type { HostStatus } from '../types';

/**
 * A run submission request from this editor is in flight. Only the submit
 * path writes it; whether a run is pending or running is in the runs store.
 */
export const runSubmittingAtom = atom(false);
/**
 * The submission waits for the person to answer a question (which tools to
 * install, the run's parameters): nothing is being sent meanwhile.
 */
export const runQuestionOpenAtom = atom(false);
export const batchCountAtom = atom(1);
export const hostStatusAtom = atom<HostStatus | null>(null);


/**
 * Per-node download progress, keyed by node id.
 *
 * Fetching a remote input used to be invisible on the canvas -- the only signal
 * was a toast in the corner, far from the node actually doing the work. Toasts
 * are for the user's own uploads; a node pulling a file from the web shows it
 * on the node.
 *
 * `total` is 0 when the server sent no Content-Length, which the node renders
 * as an indeterminate bar rather than a made-up percentage.
 */
export interface NodeDownloadProgress {
  downloaded: number;
  total: number;
  url?: string;
}

export const nodeDownloadProgressAtom = atom<Record<string, NodeDownloadProgress>>({});
