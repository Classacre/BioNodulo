// The uploads the runs of the hosted editor name. A person has uploaded them
// already (Files, or the file picker), so nothing is sent here: they are
// checked against the person's files and listed for the worker, for one run of
// the whole workflow as for every row of a sample sheet. Loaded when a hosted
// run is first started, not when the editor starts.

import type { RunInputs } from '@bionodulo/contract';
import { verifyCloudUploads } from '../../api/cloudFileList';
import type { SampleSheetRun } from '../../components/modals/BatchSampleSheetModal';
import i18n from '../../i18n';
import { isCuratedTemplateInputArtifact } from '../../localTemplates';
import type { ObjectInfo, Workflow } from '../../types';
import { collectLocalInputArtifacts } from '../../utils/workflowFiles';
import '../../i18n/locales/en-surfaces/batchSampleSheet';
import { FilesRefusedError, unsentSheetText } from './cloudFileRefusal';

interface HostedRunInputs {
  /** What the run names, for its submission; undefined when it names no upload. */
  inputs: RunInputs | undefined;
  /** The paths of the top level that are no upload of this person. */
  unsent: string[];
}

/** For each run the uploads it names, checked together: a file many runs name is asked about once. */
async function hostedRunInputs(
  runs: readonly { workflow: Workflow; parameters?: Record<string, unknown> }[], objectInfo: ObjectInfo,
): Promise<HostedRunInputs[]> {
  // The worker replaces the exact text of the workflow, so that is the key of
  // an artifact; the file it names is the text without the blanks at its ends.
  const named = runs.map(({ workflow, parameters = {} }) => (
    collectLocalInputArtifacts(workflow, parameters, objectInfo, { includeCloudUploads: true })
      .map(artifact => ({ ...artifact, file: artifact.path.trim() }))
      .filter(({ file, kind }) => !isCuratedTemplateInputArtifact({ path: file, kind }))
  ));
  const files = [...new Set(named.flat().map(artifact => artifact.file))];
  const available = files.length > 0 ? await verifyCloudUploads(files) : new Set<string>();
  return named.map(list => {
    const artifacts: NonNullable<RunInputs['artifacts']> = {};
    for (const { path, file, kind, either } of list) {
      // The website takes a folder only as a .tar, so an upload in a field
      // that takes a file or a folder is a folder only when it is one.
      if (available.has(file)) artifacts[path] = { uploadKey: file, kind: either && !/\.tar$/i.test(file) ? 'file' : kind };
    }
    return {
      inputs: Object.keys(artifacts).length > 0 ? { artifacts } : undefined,
      unsent: list.filter(({ nested, file }) => !nested && !available.has(file)).map(artifact => artifact.path),
    };
  });
}

/** The inputs of one run of the whole workflow. A file of its top level that is no upload refuses it. */
export async function stageHostedRun(
  workflow: Workflow, parameters: Record<string, unknown>, objectInfo: ObjectInfo,
): Promise<RunInputs | undefined> {
  const [{ inputs, unsent }] = await hostedRunInputs([{ workflow, parameters }], objectInfo);
  if (unsent.length > 0) throw new FilesRefusedError(unsent, [], workflow, parameters, { editorMode: true, objectInfo });
  return inputs;
}

/**
 * The inputs of every row of a sample sheet. A file one row lacks refuses the
 * whole sheet, as a cell the sheet left empty does: nothing is started, and
 * the message names the row.
 */
export async function stageSheetRows(samples: readonly SampleSheetRun[], objectInfo: ObjectInfo): Promise<(RunInputs | undefined)[]> {
  const rows = await hostedRunInputs(samples, objectInfo);
  const lacking = rows.flatMap(({ unsent }, index) => (unsent.length > 0 ? [{ sample: samples[index], paths: unsent }] : []));
  if (lacking.length > 0) throw new Error(unsentSheetText(lacking, objectInfo));
  return rows.map(row => row.inputs);
}

/** Why a sheet was not started from this row on. */
export function sheetStoppedAt({ rowIndex, name }: SampleSheetRun, reason: string): string {
  return i18n.t('batchSampleSheet.stoppedAt', { row: rowIndex + 1, name, reason });
}
