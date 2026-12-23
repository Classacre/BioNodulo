// Why a cloud run was not started, in words, when its workflow names files
// the cloud does not have: the website's refusal (422, details.missing_files)
// and the editor's own, for a file of the top level it cannot send. Loaded
// when a run is first refused for it, not when the editor starts.

import type { CloudMissingFile } from '@bionodulo/contract';
import i18n from '../../i18n';
import type { ObjectInfo, Workflow, WorkflowNode } from '../../types';
import { paramLabel } from '../../utils/paramLabels';
import { getInnerWorkflow } from '../../utils/subgraphView';
import { fileInputs, textsOf, topLevel } from '../../utils/workflowFiles';
import { nodeTitleOf } from '../issues/graphChecks';
import '../../i18n/locales/en-surfaces/cloudFiles';

/** Places a message names before it only counts them. */
const NAMED_PLACES = 3;

interface Place {
  text: string;
  /** Whether an upload can take the place of the path: it is the whole text of its field. */
  whole: boolean;
}

const metaOf = (node: WorkflowNode, objectInfo: ObjectInfo) => objectInfo[node.type] ?? node.node_info ?? null;

/** What a person calls the file: an upload's key (`uploads/<team>/<id>__<name>`) is its name to nobody. */
const shownFile = (path: string) => /^\s*uploads\/.*?__(.+)$/.exec(path)?.[1] ?? path;

function placeText(file: string, titles: readonly string[], input: string, node: WorkflowNode | undefined, objectInfo: ObjectInfo): string {
  const declared = node && metaOf(node, objectInfo)?.input_types;
  const spec = declared?.required?.[input] ?? declared?.optional?.[input];
  return i18n.t('cloudFiles.place', { file: shownFile(file), step: titles.join(' / '), input: paramLabel(input, spec) });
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

/** The sentences for these places: one for files that can be uploaded, one for those that cannot. */
function sentences(places: readonly Place[], editorMode: boolean, named = Infinity): string {
  const say = (key: string, whole: boolean): string[] => {
    const texts = [...new Set(places.filter(place => place.whole === whole).map(place => place.text))];
    if (texts.length === 0) return [];
    const more = texts.length - named;
    return [i18n.t(key, {
      files: (more > 0 ? [...texts.slice(0, named), i18n.t('runFeedback.more', { count: more })] : texts).join('; '),
    })];
  };
  return [...say(editorMode ? 'cloudFiles.hosted' : 'cloudFiles.desktop', true), ...say('cloudFiles.inText', false)].join(' ');
}

export interface CloudFileRefusal {
  title: string;
  /** For the message: the first files by name, then how many more. */
  message: string;
  /** For the console: every file by name. */
  line: string;
}

/** The website's refusal, each step named as the canvas names it; null when it lists no file. */
export function describeMissingFiles(
  missing: readonly CloudMissingFile[], workflow: Workflow, { editorMode, objectInfo }: { editorMode: boolean; objectInfo: ObjectInfo },
): CloudFileRefusal | null {
  if (missing.length === 0) return null;
  const places = missing.map((file): Place => {
    const path = file.node.split('/');
    const nodes = nodesOn(path, workflow);
    const titles = nodes.length === path.length ? nodes.map(node => nodeTitleOf(node, metaOf(node, objectInfo))) : file.titles;
    return { text: placeText(file.path, titles, file.input, nodes[path.length - 1], objectInfo), whole: file.whole_value };
  });
  const title = i18n.t('cloudFiles.title');
  return { title, message: sentences(places, editorMode, NAMED_PLACES), line: `${title}. ${sentences(places, editorMode)}` };
}

/** What to say of files of the top level the editor cannot send to the cloud, before anything is submitted. */
export function unsentFilesText(
  paths: readonly string[], workflow: Workflow, parameters: Record<string, unknown>,
  { editorMode, objectInfo }: { editorMode: boolean; objectInfo: ObjectInfo },
): string {
  const inputs = [...fileInputs(topLevel(workflow, parameters), objectInfo)].filter(input => input.path.length === 0);
  const places = paths.map((path): Place => {
    const at = inputs.find(input => textsOf(input.value).includes(path));
    // A file parameter no step reads is named by the parameter itself.
    const parameter = at ? '' : Object.keys(parameters).find(name => textsOf(parameters[name]).includes(path)) ?? '';
    const titles = at ? [nodeTitleOf(at.node, metaOf(at.node, objectInfo))] : [i18n.t('parameters.runPromptTitle')];
    return { text: placeText(path, titles, at?.input ?? parameter, at?.node, objectInfo), whole: true };
  });
  return sentences(places, editorMode, NAMED_PLACES);
}
