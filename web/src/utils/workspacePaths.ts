// Paths and files of the workspace as the Workspace panel and the file
// picker of a node both read them. A small module of its own, so the canvas
// does not pull the lazily loaded panel into its chunk.
import type { CloudFile } from '@bionodulo/contract';

/**
 * The workspace API answers with paths relative to its configured root, in
 * the host's separators; '.' is the root itself, which is requested as ''.
 */
export function workspaceRelativePath(path: string): string {
  const normalized = path.replace(/\\/g, '/');
  return normalized === '.' ? '' : normalized;
}

/**
 * An uploaded cloud file a run can take as an input: one under uploads/
 * whose upload has been verified. One still pending is neither dragged nor
 * offered until a retry verifies it.
 */
export function isUsableCloudUpload(file: Pick<CloudFile, 'key' | 'verificationPending'>): boolean {
  return file.key.startsWith('uploads/') && !file.verificationPending;
}
