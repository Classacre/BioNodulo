// The local files a desktop run in the cloud reads, uploaded before it is
// submitted. Loaded when such a run is first started, not when the editor
// starts.

import type { RunInputs } from '@bionodulo/contract';
import {
  localDirectorySize,
  localFileSize,
  uploadWorkspaceDirectoryToCloud,
  uploadWorkspaceFileToCloud,
} from '../../api/cloudFiles';
import i18n from '../../i18n';
import { confirmDialog } from '../../state/dialogs';
import type { ObjectInfo, Workflow } from '../../types';
import { baseName, collectLocalInputArtifacts } from '../../utils/workflowFiles';
import '../../i18n/locales/en-surfaces/console';
import { unsentFilesText } from './cloudFileRefusal';

/** A local input of at least this size asks before it is uploaded. */
const LARGE_CLOUD_INPUT_BYTES = 50 * 1024 * 1024;

/** Uploads the files a run names, asking first for large ones; one of the top level that cannot be sent refuses the run before anything is uploaded. */
export async function stageDesktopRun(
  workflow: Workflow, parameters: Record<string, unknown>, objectInfo: ObjectInfo,
): Promise<RunInputs | undefined> {
  // The worker replaces the exact text of the workflow, so that is the key of
  // an artifact; the file it names is the text without the blanks at its ends.
  const localArtifacts = collectLocalInputArtifacts(workflow, parameters, objectInfo)
    .map(artifact => ({ ...artifact, file: artifact.path.trim() }));
  const artifacts: NonNullable<RunInputs['artifacts']> = {};
  const sized = await Promise.all(localArtifacts.map(async (artifact): Promise<typeof artifact & { size: number | null; reason?: string }> => {
    // A field that takes a file or a folder: only a file has a size of its own.
    const asFile = artifact.either ? await localFileSize(artifact.file).catch(() => null) : null;
    if (asFile !== null) return { ...artifact, kind: 'file', size: asFile };
    const directory = artifact.kind === 'directory';
    try {
      return { ...artifact, size: await (directory ? localDirectorySize(artifact.file) : localFileSize(artifact.file)) };
    } catch (err) {
      // The scan of a folder says what is wrong with it; of a file only that it cannot be read.
      return { ...artifact, size: null, reason: directory && err instanceof Error ? err.message : undefined };
    }
  }));
  const unsent = sized.filter(artifact => artifact.size === null && !artifact.nested);
  if (unsent.length > 0) {
    const text = unsentFilesText(unsent.map(artifact => artifact.path), workflow, parameters, { editorMode: false, objectInfo });
    throw new Error([text, ...new Set(unsent.flatMap(artifact => artifact.reason ?? []))].join(' '));
  }
  if (sized.some(({ size }) => size !== null && size >= LARGE_CLOUD_INPUT_BYTES)) {
    if (!await confirmDialog(i18n.t('console.actions.cloudLargeFilesConfirm'))) {
      throw new Error(i18n.t('console.actions.cloudInputUploadCancelled'));
    }
  }
  for (const { path, file, kind, size } of sized) {
    if (size === null) continue;
    const key = await (kind === 'directory'
      ? uploadWorkspaceDirectoryToCloud(file, baseName(file))
      : uploadWorkspaceFileToCloud(file, baseName(file))
    ).catch(() => null);
    if (!key) throw new Error(i18n.t('console.actions.cloudUploadFailed', { name: baseName(file) }));
    artifacts[path] = { uploadKey: key, kind };
  }
  return Object.keys(artifacts).length > 0 ? { artifacts } : undefined;
}
