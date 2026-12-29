// The files a desktop run in the cloud reads. A file of this computer is
// uploaded before the run is submitted, after the person has said yes to a
// question that names it; a file that is in the cloud already is only checked.
// Loaded when such a run is first started, not when the editor starts.

import type { CloudMissingFile, CloudRunValues, PreflightReport, RunCompute, RunInputs } from '@bionodulo/contract';
import { getDefaultStore } from 'jotai';
import { apiPost } from '../../api/client';
import {
  localDirectorySize,
  localFileSize,
  uploadWorkspaceDirectoryToCloud,
  uploadWorkspaceFileToCloud,
} from '../../api/cloudFiles';
import { verifyCloudUploads } from '../../api/cloudFileList';
import { cloudAccount } from '../../auth/authStorage';
import i18n from '../../i18n';
import { toast } from '../../state/notifications';
import { runUploadingAtom } from '../../state/runAtoms';
import { removeTransfer, transfersAtom } from '../../state/transfers';
import type { ObjectInfo, Workflow } from '../../types';
import { baseName, collectLocalInputArtifacts, type LocalInputArtifact } from '../../utils/workflowFiles';
import type { RunNote } from '../runFeedback/runFeedback';
import '../../i18n/locales/en-surfaces/cloudRunQuestion';
import '../../i18n/locales/en-surfaces/console';
import { FilesRefusedError } from './cloudFileRefusal';
import { askBeforeCloudRun, whereTheRunIsFound } from './cloudRunQuestion';

/** The press the files are sent for. */
export interface CloudRunPress {
  /** Set when the person stopped the press, or answered the question with no: nothing more is sent. */
  halted: boolean;
  /** Settles at Stop. */
  stopped: Promise<void>;
  /** The machine the person said yes to. */
  machine?: RunCompute;
  /** What the message of the started run says beside its progress. */
  note?: RunNote;
}

interface StagedInput extends LocalInputArtifact {
  /** The file the text names, without the blanks at its ends. */
  file: string;
  /** Null when this computer cannot send it. */
  size: number | null;
  /** What the scan of a folder says is wrong with it. */
  reason?: string;
}

async function sizeOnThisComputer(artifact: LocalInputArtifact): Promise<StagedInput> {
  const input = { ...artifact, file: artifact.path.trim() };
  // A field that takes a file or a folder: only a file has a size of its own.
  const asFile = input.either ? await localFileSize(input.file).catch(() => null) : null;
  if (asFile !== null) return { ...input, kind: 'file', size: asFile };
  const directory = input.kind === 'directory';
  try {
    return { ...input, size: await (directory ? localDirectorySize(input.file) : localFileSize(input.file)) };
  } catch (err) {
    // The scan of a folder says what is wrong with it; of a file only that it cannot be read.
    return { ...input, size: null, reason: directory && err instanceof Error ? err.message : undefined };
  }
}

/**
 * The files such a run would lack at any depth, by the rule the website refuses
 * a run with. Empty when the engine of this computer does not answer: the
 * website still refuses the run then, only later.
 */
async function filesTheCloudLacks(workflow: Workflow, cloudRun: CloudRunValues): Promise<readonly CloudMissingFile[]> {
  try {
    const report = await apiPost<Partial<PreflightReport>>('/workflow/validate', { workflow, cloud_run: cloudRun });
    return report.preflight?.cloud_missing_files ?? [];
  } catch {
    return [];
  }
}

/**
 * The inputs of a run of `workflow`. Refused, before anything is asked or
 * sent, when the cloud would lack a file; undefined, with `press` halted, when
 * the person said no or stopped it.
 */
export async function stageDesktopRun(
  workflow: Workflow, parameters: Record<string, unknown>, objectInfo: ObjectInfo, press: CloudRunPress,
): Promise<RunInputs | undefined> {
  const account = cloudAccount()?.id;
  // The worker replaces the exact text of the workflow, so that is the key of
  // an artifact.
  const inputs = await Promise.all(
    collectLocalInputArtifacts(workflow, parameters, objectInfo, { includeCloudUploads: true }).map(sizeOnThisComputer),
  );
  // "uploads/" is also a folder of the workspace, where pasted files go: only
  // what is not there can be the key of a cloud file.
  const keys = inputs.filter(input => input.size === null && input.file.startsWith('uploads/')).map(input => input.file);
  const inCloud = keys.length > 0 ? await verifyCloudUploads(keys) : new Set<string>();
  const artifacts: NonNullable<RunInputs['artifacts']> = {};
  for (const { path, file, kind, either, size } of inputs) {
    // The website takes a folder only as a .tar.
    if (size === null && inCloud.has(file)) artifacts[path] = { uploadKey: file, kind: either && !/\.tar$/i.test(file) ? 'file' : kind };
  }
  const local = inputs.filter((input): input is StagedInput & { size: number } => input.size !== null);
  // Two texts may name one file (one with a blank at its end): it is asked about and sent once.
  const idOf = ({ kind, file }: StagedInput) => `${kind}:${file}`;
  const files = [...new Map(local.map(input => [idOf(input), input])).values()];

  const unsent = inputs.filter(input => input.size === null && !(input.path in artifacts));
  // Asked also when there is nothing to send: only the rule names a file inside a longer text.
  const lacking = await filesTheCloudLacks(workflow, { parameters, uploaded: [...Object.keys(artifacts), ...local.map(input => input.path)] });
  const refused = unsent.filter(input => !input.nested);
  if (refused.length > 0 || lacking.length > 0) {
    const named = new Set([...refused.map(input => input.path), ...lacking.map(file => file.path)]);
    throw new FilesRefusedError(refused.map(input => input.path), lacking, workflow, parameters, {
      editorMode: false, objectInfo, reasons: unsent.flatMap(input => (input.reason && named.has(input.path) ? [input.reason] : [])),
    });
  }

  const answer = await askBeforeCloudRun(workflow, parameters, objectInfo, files);
  if (!answer.go) press.halted = true;
  if (press.halted) return undefined;
  press.machine = answer.go ? answer.machine : undefined;
  press.note = whereTheRunIsFound();

  const store = getDefaultStore();
  const sent = new Map<string, string>();
  const earlier = new Set(store.get(transfersAtom).map(transfer => transfer.id));
  const ownUploads = () => store.get(transfersAtom)
    .filter(({ id, direction, name }) => !earlier.has(id) && direction === 'upload' && files.some(({ file }) => baseName(file) === name));
  try {
    if (files.length > 0) store.set(runUploadingAtom, workflow.id ?? null);
    for (const input of files) {
      const { file, kind } = input;
      const name = baseName(file);
      // The yes was given for this account and its team.
      if (cloudAccount()?.id !== account) throw new Error(i18n.t('cloudRunQuestion.accountChanged'));
      const upload = kind === 'directory' ? uploadWorkspaceDirectoryToCloud(file, name) : uploadWorkspaceFileToCloud(file, name);
      const key = await Promise.race([upload.catch(() => null), press.stopped.then(() => null)]);
      if (press.halted) {
        // The backend goes on with the file it is sending; no other is sent and no run is started.
        toast.info(i18n.t('cloudRunQuestion.stoppedTitle'), { message: i18n.t('cloudRunQuestion.stoppedMessage', { name }) });
        return undefined;
      }
      if (!key) {
        const reason = ownUploads().pop()?.error;
        throw new Error([i18n.t('console.actions.cloudUploadFailed', { name }), ...(reason ? [reason] : [])].join('. '));
      }
      sent.set(idOf(input), key);
    }
    // The run says that they arrived. Left open, the window of the transfers would cover its message.
    for (const { id, status } of ownUploads()) if (status === 'done') removeTransfer(id);
  } finally {
    store.set(runUploadingAtom, null);
  }
  for (const input of local) artifacts[input.path] = { uploadKey: sent.get(idOf(input))!, kind: input.kind };
  if (cloudAccount()?.id !== account) throw new Error(i18n.t('cloudRunQuestion.accountChanged'));
  return Object.keys(artifacts).length > 0 ? { artifacts } : undefined;
}
