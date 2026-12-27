// Why a cloud run was not started, in words, when its workflow names files
// the cloud does not have: the website's refusal (422, details.missing_files)
// and the editor's own, for a file of the top level it cannot send, of one run
// or of the rows of a sample sheet. And the other way round: why a run on this
// computer was not started when a step names a file that is only in the cloud.
// Loaded with the first run it concerns, not when the editor starts.

import type { CloudMissingFile } from '@bionodulo/contract';
import { ApiError, apiGet } from '../../api/client';
import { localFileSize } from '../../api/cloudFiles';
import type { SampleSheetRun } from '../../components/modals/BatchSampleSheetModal';
import i18n from '../../i18n';
import { toast } from '../../state/notifications';
import type { ObjectInfo, Workflow, WorkflowNode } from '../../types';
import { paramLabel } from '../../utils/paramLabels';
import { getInnerWorkflow } from '../../utils/subgraphView';
import { cloudFileName, collectLocalInputArtifacts, fileInputs, isOnePath, pathTextsOf, textsOf, topLevel } from '../../utils/workflowFiles';
import { nodeTitleOf } from '../issues/graphChecks';
import { RUN_GATE_TOAST_ID, upstreamOf } from '../issues/useRunGate';
import '../../i18n/locales/en-surfaces/batchSampleSheet';
import '../../i18n/locales/en-surfaces/cloudFiles';
import '../../i18n/locales/en-surfaces/runFeedback';
import type { RunRequest } from './runSubmission';

/** Places a message names before it only counts them. */
const NAMED_PLACES = 3;

interface Place {
  text: string;
  /** Whether an upload can take the place of the path: it is the whole text of its field. */
  whole: boolean;
}

const metaOf = (node: WorkflowNode, objectInfo: ObjectInfo) => objectInfo[node.type] ?? node.node_info ?? null;

function placeText(file: string, titles: readonly string[], input: string, node: WorkflowNode | undefined, objectInfo: ObjectInfo): string {
  const declared = node && metaOf(node, objectInfo)?.input_types;
  const spec = declared?.required?.[input] ?? declared?.optional?.[input];
  return i18n.t('cloudFiles.place', { file: cloudFileName(file), step: titles.join(' / '), input: paramLabel(input, spec) });
}

/** The nodes an id path (`<subgraph>/<node>`) leads through, as far as the open workflow still has them. */
function nodesOn(path: readonly string[], workflow: Workflow): WorkflowNode[] {
  const found: WorkflowNode[] = [];
  let level: readonly WorkflowNode[] = workflow.nodes ?? [];
  for (const id of path) {
    const node = level.find(candidate => candidate.id === id);
    if (!node) break;
    found.push(node);
    level = getInnerWorkflow(node)?.nodes ?? [];
  }
  return found;
}

/** The places in words, the first `named` of them and how many more. */
function listed(places: readonly Place[], named: number): string {
  const texts = [...new Set(places.map(place => place.text))];
  const more = texts.length - named;
  return (more > 0 ? [...texts.slice(0, named), i18n.t('runFeedback.more', { count: more })] : texts).join('; ');
}

/**
 * The sentences for these places: one for files that can be uploaded, after
 * the word that nothing was started (not `afterStart`, when other runs of the
 * press were), and one for those that cannot.
 */
function sentences(places: readonly Place[], editorMode: boolean, named = Infinity, afterStart = false): string {
  const say = (key: string, whole: boolean): string[] => {
    const files = listed(places.filter(place => place.whole === whole), named);
    return files ? [i18n.t(key, { files })] : [];
  };
  const uploadable = say(editorMode ? 'cloudFiles.hosted' : 'cloudFiles.desktop', true);
  const nothingStarted = uploadable.length > 0 && !afterStart ? [i18n.t('cloudFiles.nothingStarted')] : [];
  return [...nothingStarted, ...uploadable, ...say('cloudFiles.inText', false)].join(' ');
}

export interface CloudFileRefusal {
  title: string;
  /** For the message: the first files by name, then how many more. */
  message: string;
  /** For the console: every file by name. */
  line: string;
}

/** The files the engine's rule or the website listed, each step named as the canvas names it. */
function missingPlaces(missing: readonly CloudMissingFile[], workflow: Workflow, objectInfo: ObjectInfo): Place[] {
  return missing.map((file): Place => {
    const path = file.node.split('/');
    const nodes = nodesOn(path, workflow);
    const titles = nodes.length === path.length ? nodes.map(node => nodeTitleOf(node, metaOf(node, objectInfo))) : file.titles;
    return { text: placeText(file.path, titles, file.input, nodes[path.length - 1], objectInfo), whole: file.whole_value };
  });
}

/** The website's refusal, each step named as the canvas names it; null when it lists no file. `afterStart`: other runs of the press were started. */
export function describeMissingFiles(
  missing: readonly CloudMissingFile[], workflow: Workflow, { editorMode, objectInfo }: { editorMode: boolean; objectInfo: ObjectInfo },
  { afterStart = false } = {},
): CloudFileRefusal | null {
  if (missing.length === 0) return null;
  const places = missingPlaces(missing, workflow, objectInfo);
  const title = i18n.t('cloudFiles.title');
  return { title, message: sentences(places, editorMode, NAMED_PLACES, afterStart), line: `${title}. ${sentences(places, editorMode, Infinity, afterStart)}` };
}

/** Where a workflow names these files, for a run with these parameter values: at its top level, or `atAnyDepth`. */
function unsentPlaces(
  paths: readonly string[], workflow: Workflow, parameters: Record<string, unknown>, objectInfo: ObjectInfo, atAnyDepth = false,
): Place[] {
  const inputs = [...fileInputs(topLevel(workflow, parameters), objectInfo)].filter(input => atAnyDepth || input.path.length === 0)
    .sort((a, b) => a.path.length - b.path.length);
  return paths.map((path): Place => {
    const at = inputs.find(input => pathTextsOf(input).includes(path));
    // A file parameter no step reads is named by the parameter itself.
    const parameter = at ? '' : Object.keys(parameters).find(name => textsOf(parameters[name]).includes(path)) ?? '';
    const titles = at ? [...nodesOn(at.path, workflow), at.node].map(node => nodeTitleOf(node, metaOf(node, objectInfo)))
      : [i18n.t('parameters.runPromptTitle')];
    return { text: placeText(path, titles, at?.input ?? parameter, at?.node, objectInfo), whole: isOnePath(path, at?.shape) };
  });
}

/**
 * The editor cannot send files the run reads: nothing was asked, uploaded or
 * submitted. `unsent` are files of the top level it could not find or send,
 * `missing` those the engine's rule finds at any depth: one message names
 * both, the first few, and `line` names them all for the console.
 */
export class FilesRefusedError extends Error {
  readonly line: string;

  constructor(
    unsent: readonly string[], missing: readonly CloudMissingFile[], workflow: Workflow, parameters: Record<string, unknown>,
    { editorMode, objectInfo, reasons = [] }: { editorMode: boolean; objectInfo: ObjectInfo; reasons?: readonly string[] },
  ) {
    // The rule names a file by itself where the step holds a longer text.
    const rest = unsent.filter(path => !missing.some(file => file.path.trim() === path.trim() || (!file.whole_value && path.includes(file.path))));
    const places = [...missingPlaces(missing, workflow, objectInfo), ...unsentPlaces(rest, workflow, parameters, objectInfo)];
    const say = (named?: number) => [sentences(places, editorMode, named), ...new Set(reasons)].join(' ');
    super(say(NAMED_PLACES));
    this.name = 'FilesRefusedError';
    this.line = say();
  }
}

/** A key of the team's cloud files: uploads/<team>/<id>__<name>. A file pasted into this workspace is uploads/<name>. */
const CLOUD_KEY = /^uploads\/[^/]+\/[^/]*__/;

/** Whether a file of the folder beside `key` carries it as a prefix: a tool index is named by one. */
async function startsAFileHere(key: string): Promise<boolean> {
  const cut = key.lastIndexOf('/');
  const [folder, prefix] = cut < 0 ? ['', key] : [key.slice(0, cut), key.slice(cut + 1)];
  if (!prefix) return false;
  const listing = await apiGet<{ entries?: { name?: unknown }[] }>(`/workspace/files?path=${encodeURIComponent(folder)}`)
    .catch(() => null);
  return (listing?.entries ?? []).some(entry => typeof entry.name === 'string' && entry.name.startsWith(prefix));
}

/**
 * Whether nothing is in the workspace under this key. The file route answers
 * 404 for a folder too, so the listing is asked before the key is taken for a
 * cloud file: it answers 404 only for a path that is not there. Any other
 * failure says nothing about the file: the engine then tells what is wrong.
 *
 * A step can also name a tool index by its prefix (`.../genome` for
 * `genome.1.bt2` and its siblings): no file or folder has that name, so the
 * folder beside it is listed before the key is taken for one only the cloud has.
 */
async function isNotHere(key: string): Promise<boolean> {
  const notFound = (err: unknown) => err instanceof ApiError && err.status === 404;
  const absent = await localFileSize(key).then(() => false, notFound)
    && await apiGet(`/workspace/files?path=${encodeURIComponent(key)}`).then(() => false, notFound);
  return absent && !await startsAFileHere(key);
}

/**
 * Whether a run on this computer reads no file that is only in the cloud. A
 * step holds the key of such a file after it was dragged here from the Cloud
 * tab of Files, or when the workflow comes from the hosted editor. Otherwise a
 * message names the files and says how to get them, unless nobody pressed
 * anything. Of a run of selected nodes only what they read counts.
 */
export async function hasNoCloudOnlyFile(
  runs: readonly { workflow: Workflow; parameters?: Record<string, unknown> }[], objectInfo: ObjectInfo,
  { targetNodes, trigger }: Pick<RunRequest, 'targetNodes' | 'trigger'>,
): Promise<boolean> {
  const places: Place[] = [];
  const onlyThere = new Map<string, Promise<boolean>>();
  for (const { workflow: whole, parameters = {} } of runs) {
    const executed = targetNodes && upstreamOf(whole, targetNodes);
    const workflow = executed ? { ...whole, nodes: whole.nodes.filter(node => executed.has(node.id)) } : whole;
    const paths: string[] = [];
    for (const { path } of collectLocalInputArtifacts(workflow, parameters, objectInfo, { includeCloudUploads: true })) {
      const key = path.trim();
      if (!CLOUD_KEY.test(key)) continue;
      if (!onlyThere.has(key)) onlyThere.set(key, isNotHere(key));
      if (await onlyThere.get(key)) paths.push(path);
    }
    places.push(...unsentPlaces(paths, workflow, parameters, objectInfo, true));
  }
  if (places.length === 0) return true;
  if (trigger === 'auto') return false;
  toast.error(i18n.t('cloudFiles.onlyInCloudTitle'), {
    id: RUN_GATE_TOAST_ID, duration: 0, message: i18n.t('cloudFiles.onlyInCloud', { files: listed(places, NAMED_PLACES) }),
  });
  return false;
}

/** The same for the rows of a sample sheet in the hosted editor: each place with the row it is in, the first few named. */
export function unsentSheetText(rows: readonly { sample: SampleSheetRun; paths: readonly string[] }[], objectInfo: ObjectInfo): string {
  const places = rows.flatMap(({ sample: { rowIndex, name, workflow, parameters = {} }, paths }) => (
    unsentPlaces(paths, workflow, parameters, objectInfo).map(place => ({
      ...place, text: i18n.t('batchSampleSheet.rowPlace', { row: rowIndex + 1, name, place: place.text }),
    }))
  ));
  return sentences(places, true, NAMED_PLACES);
}
