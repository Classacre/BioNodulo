import { atom } from 'jotai';
import type { CheckpointRecord } from '../hooks/workflow/useWorkflowRuntimeArtifacts';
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
/** The workflow whose files the desktop app sends to the cloud before its run, or null: Stop can end that. */
export const runUploadingAtom = atom<string | null>(null);
export const batchCountAtom = atom(1);
/** Run shows what would run without running it (the local editor's dry-run preview). */
export const dryRunPreviewAtom = atom(false);
/** The checkpoint the next run of the open workflow resumes from, chosen in Runtime artifacts. */
export const resumeCheckpointAtom = atom<{ label: string; checkpoint: CheckpointRecord } | null>(null);
export const hostStatusAtom = atom<HostStatus | null>(null);


/**
 * Download progress of the steps of a run, keyed by nodeDownloadKey.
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

/** A step of one run: two workflows with the same node ids may download at the same time. */
export function nodeDownloadKey(runId: string, nodeId: string): string {
  return `${runId}/${nodeId}`;
}
