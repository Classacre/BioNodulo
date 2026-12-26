// The local files and folders a cloud run needs, so that Run on Cloud can
// upload them before it submits. The backend decides which files a run would
// lack (bionodulo/workflow/cloud_files.py) and the website refuses such a run;
// this collection may name more than that rule, never less, or a person would
// be told to upload a file the editor does not send. Both read the same cases
// (tests/fixtures/cloud_file_cases.json) and the same lists of types. Prefer
// declared node input types over parameter-name guessing; the small input-node
// fallback preserves legacy template aliases.
import { CLOUD_FILE_TYPES, CLOUD_FOLDER_TYPES } from '@bionodulo/contract';
import { isFlagOn } from '../components/canvas/model/nodeFlags';
import type { InputSpec, NodeMetadata, ObjectInfo, Workflow, WorkflowEdge, WorkflowNode, WorkflowParameter } from '../types';
import { isDrawingOnly } from './drawingOnly';

/**
 * What a person calls a file of the team's cloud storage. Its key carries a
 * random id before the name (`uploads/<team>/<id>__reads.csv`, and
 * `uploads/<name>` for one pasted into this workspace), which is its name to
 * nobody: only what is shown loses that part, never the key itself.
 */
export function cloudFileName(path: string): string {
  return /^\s*uploads\/.*?__(.+)$/.exec(path)?.[1] ?? path;
}
import { inputGathers } from './inputLinks';
import { isNodeInputVisible } from './nodeInputVisibility';
import { getInnerWorkflow, getSubgraphPorts } from './subgraphView';

const DIRECTORY_TYPES: ReadonlySet<string> = new Set(CLOUD_FOLDER_TYPES);
const FILE_TYPES: ReadonlySet<string> = new Set(CLOUD_FILE_TYPES);
/**
 * Types of data files that some steps also use for a word (gtf22, NA12878):
 * only a text written like a file counts. They are not among the types of the
 * contract, whose lists say that any value is a file. The backend keeps the
 * same list (FILE_OR_WORD_TYPES in bionodulo/workflow/cloud_files.py); the
 * shared cases hold the two together.
 */
const FILE_OR_WORD_TYPES: ReadonlySet<string> = new Set(['GFF3', 'TGZ', 'PAF', 'HMM', 'TXT']);

/**
 * How a text that is more than one path shows it, by the shape a step gives
 * its text (`files_in_text`; TEXT_SHAPES in bionodulo/core/files_read.py says
 * where the files stand in it). The worker replaces whole texts, so a file
 * inside such a text cannot be sent: the backend's rule names it.
 */
const MORE_THAN_A_PATH: Readonly<Record<string, RegExp>> = {
  path: /(?!)/,
  list: /[,\r\n]/,
  json: /[,\r\n]/,
  lines: /[\r\n]/,
  'path:column': /^(?![a-z][\w+.-]*:[\\/][^:]*$).+:/is,
  'path::group': /^.+::/s,
  address: /^@|^[\w-]+::|,|.:[^:/\\]*$|\[[^[\]/\\]*:[^[\]/\\]*\]$/,
};
/** Shapes of a text that may as well hold data: only what is written like this is taken for a file, as in cloud_files.py. */
const FILE_OR_DATA: ReadonlySet<string> = new Set(['path', 'json']);
const WRITTEN_LIKE_A_FILE = /^(?:(?:~?[/\\]|[A-Z]:[/\\])[^<>"|?*=\r\n]*|[^\s<>"|?*=]+)\.[A-Z][A-Z0-9]*$/i;

function isJson(text: string): boolean {
  if (!/^[[{]/.test(text)) return false;
  try {
    JSON.parse(text);
    return true;
  } catch {
    return false;
  }
}

/** Whether a text of this shape is one path and nothing else; without a shape any text is. */
export function isOnePath(text: string, shape: string | undefined): boolean {
  if (!shape) return true;
  const more = MORE_THAN_A_PATH[shape];
  return more !== undefined && !more.test(text.trim()) && !(shape === 'json' && isJson(text.trim()));
}

const INPUT_SOURCE_KEYS = new Set([
  'path', 'file', 'filepath', 'file_path', 'input', 'input_file',
  'reference', 'reads', 'fastq', 'fasta', 'sam', 'bam', 'vcf',
  'annotation', 'sample_sheet', 'directory', 'dir_path',
]);

/** Older names of an input step's one source: read only while the name that replaced them is empty. */
const OLDER_SOURCE_KEYS = new Set(['file_path', 'dir_path']);

function normalizedTypes(value: string | undefined): string[] {
  return String(value || '')
    .trim()
    .toUpperCase()
    .split(/[|,+/]/)
    .map(type => type.trim())
    .filter(Boolean);
}

/** What a value of a declared type names. */
interface Declared {
  kind: LocalInputArtifactKind;
  /** The type takes a file or a folder: only the path itself can tell which. */
  either?: true;
  /** The type is also used for words: only a text written like a file counts. */
  orWord?: true;
  /** Such a word may hold a dot (N.meningitidis), so a text without a folder may still be one. */
  dottedWord?: true;
  /** The input holds a file inside a text of this shape. */
  shape?: string;
  /** Only the shape says so: the type is one of plain text, and what is no path is no reason to refuse the run. */
  plainText?: true;
}

/** What the values of this type name, null when neither a file nor a folder. */
function declaredBy(type: string | undefined): Declared | null {
  const bases = normalizedTypes(type).map(name => (name.endsWith('_LIST') ? name.slice(0, -5) : name));
  const file = bases.some(base => FILE_TYPES.has(base) || base.endsWith('_FILE'));
  if (bases.some(base => DIRECTORY_TYPES.has(base) || base.endsWith('_DIR'))) {
    return file ? { kind: 'directory', either: true } : { kind: 'directory' };
  }
  if (file) return { kind: 'file' };
  if (!bases.some(base => FILE_OR_WORD_TYPES.has(base))) return null;
  return { kind: 'file', orWord: true, ...(bases.includes('TXT') ? { dottedWord: true as const } : {}) };
}

const holdsFolder = (path: string) => /[\\/]/.test(path);

/** Whether a text of such a type is written like a file: with a folder, or with an extension that begins with a letter. */
const looksLikeFile = (path: string) => holdsFolder(path) || /\.[a-z][a-z0-9]*$/i.test(path.trim());

const PARAMETER_REFERENCE = /\{\{\s*([A-Za-z_][A-Za-z0-9_.-]*)\s*\}\}/;
const PARAMETER_ONLY = /^\{\{\s*([A-Za-z_][A-Za-z0-9_.-]*)\s*\}\}$/;

/** Whether a text may name a local file. The text itself is kept as it stands: the worker replaces exact texts. */
function isLocalPath(value: string, includeCloudUploads: boolean): boolean {
  const path = value.trim();
  if (!path || path.length > 4096 || /\r|\n/.test(path)) return false;
  if (PARAMETER_REFERENCE.test(path)) return false;
  // A scheme has two letters or more (C:// is a drive), and file:// names a file of this computer.
  if (/^(?!file:)[a-z][a-z0-9+.-]+:\/\//i.test(path)) return false;
  return includeCloudUploads || !/^uploads\//i.test(path);
}

export type LocalInputArtifactKind = 'file' | 'directory';

export interface LocalInputArtifact {
  /** The path as the workflow holds it, blanks at its ends included. */
  path: string;
  kind: LocalInputArtifactKind;
  /** Named only inside subgraphs, or only by a text that may be a word: sent when it exists, and no reason to refuse the run. */
  nested?: true;
  /** Every place that names it takes a file or a folder, so `kind` is not certain. */
  either?: true;
}

type Values = Record<string, unknown>;

const record = (value: unknown): Values => (value && typeof value === 'object' && !Array.isArray(value) ? value as Values : {});

/** A file or folder input that has a value, wherever in the workflow it is. */
export interface FileInput extends Declared {
  /** The ids of the subgraphs around the node, the outermost first. */
  path: readonly string[];
  node: WorkflowNode;
  input: string;
  /** The value, with a parameter that stands alone replaced by its own. */
  value: unknown;
  /** A parameter of the workflow brings the value. */
  fromParameter: boolean;
}

interface Level {
  nodes: readonly WorkflowNode[];
  edges: readonly WorkflowEdge[];
  /** The values of the workflow parameters this level knows. */
  parameters: Values;
}

/** A value and the parameters of the level it was written in; 'link' when only the run will know it. */
type Given = { value: unknown; parameters: Values } | 'link' | undefined;

function parameterValues(declared: readonly WorkflowParameter[] | undefined, given: Values): Values {
  const values: Values = { ...given };
  for (const parameter of Array.isArray(declared) ? declared : []) {
    if (parameter?.name && !(parameter.name in given)) values[parameter.name] = parameter.value ?? parameter.default;
  }
  return values;
}

/** The engine's binding, for a parameter that is the whole text; one inside other text is left as it stands. A value without one is handed back itself. */
function bound(value: unknown, parameters: Values): unknown {
  if (Array.isArray(value)) {
    const items = value.map(item => bound(item, parameters));
    return items.some((item, index) => item !== value[index]) ? items : value;
  }
  const name = typeof value === 'string' ? PARAMETER_ONLY.exec(value)?.[1] : undefined;
  return name === undefined ? value : parameters[name] ?? value;
}

/** Whether a failure of the step does not stop the run (the engine's continues_on_fail). */
function continuesOnFail(node: WorkflowNode | undefined): boolean {
  return [record(node), record(record(node).meta)].some(from => Boolean(from.continueOnFail || from.continue_on_fail));
}

function metadataForNode(node: WorkflowNode, objectInfo: ObjectInfo): NodeMetadata | undefined {
  return node.node_info?.input_types ? node.node_info : (objectInfo[node.type] ?? node.node_info);
}

function isInputNode(node: WorkflowNode, meta: NodeMetadata | undefined): boolean {
  return node.type.startsWith('input_') || String(meta?.category || '').toLowerCase() === 'input';
}

/** Whether the input is shown for the step's other values. One that is not known yet may show it. */
function mayBeShown(name: string, spec: InputSpec | undefined, meta: NodeMetadata | undefined, given: (name: string) => Given): boolean {
  const show = spec?.displayOptions?.show;
  if (!spec || !show) return true;
  const known: Values = {};
  const decided = Object.entries(show).filter(([controller]) => {
    const source = given(controller);
    if (source === 'link') return false;
    if (source) known[controller] = bound(source.value, source.parameters);
    return !(typeof known[controller] === 'string' && PARAMETER_REFERENCE.test(known[controller]));
  });
  return isNodeInputVisible(name, { ...spec, displayOptions: { show: Object.fromEntries(decided) } }, meta, known);
}

/**
 * Every file or folder input that has a value a run may read, at every depth
 * of subgraphs. A value is what the engine would resolve: what a subgraph's
 * port hands in (of several into one input the last, or all of them, also
 * beside a link inside, where the input gathers), then the node's inputs,
 * widgets and params (params before widgets in a node without inputs). Left out
 * is what no run reads: muted and bypassed steps with everything inside them, a
 * value behind a link (unless the link's source may fail and the run goes on,
 * when the step falls back on it), a hidden input, a default and an accession.
 */
export function* fileInputs(
  level: Level, objectInfo: ObjectInfo, path: readonly string[] = [], handed: ReadonlyMap<string, Given[]> = new Map(),
): Generator<FileInput> {
  const byId = new Map(level.nodes.map(node => [node.id, node]));
  const linked = new Set(level.edges
    .filter(edge => edge?.to && !continuesOnFail(byId.get(edge.from?.node)))
    .map(edge => `${edge.to.node}:${edge.to.input}`));

  for (const node of level.nodes) {
    if (isDrawingOnly(node) || isFlagOn(node, 'muted') || isFlagOn(node, 'bypassed')) continue;
    // An importer may write a node's values under inputs or widgets, which the editor itself does not use.
    const params = record(node.params);
    const widgets = record(record(node).widgets);
    const inputs = record(record(node).inputs);
    const inner = node.type === 'subgraph' ? getInnerWorkflow(node) : null;
    // Without inputs the engine takes the params for them, so they go before the
    // widgets. A subgraph node's params are read only while it has no inputs.
    const hasInputs = Object.keys(inputs).length > 0;
    const sources = inner ? (hasInputs ? [] : [params]) : hasInputs ? [widgets, params] : [params, widgets];
    const meta = metadataForNode(node, objectInfo);
    const specs: Record<string, InputSpec> = { ...meta?.input_types?.required, ...meta?.input_types?.optional };
    const handedIn = (name: string): Given[] => {
      const values = handed.get(`${node.id}:${name}`) ?? [];
      return inputGathers(node, meta, name) ? values : values.slice(-1);
    };
    const given = (name: string): Given => {
      const ports = handedIn(name);
      // Several values gathered into one input are known to the run alone, as one.
      if (linked.has(`${node.id}:${name}`) || ports.length > 1) return 'link';
      if (ports.length) return ports[0];
      if (name in inputs) {
        const entry = inputs[name];
        return { value: 'value' in record(entry) ? record(entry).value : entry, parameters: level.parameters };
      }
      const source = sources.find(values => name in values);
      return source && { value: source[name], parameters: level.parameters };
    };

    if (inner) {
      const toInner = new Map<string, Given[]>();
      for (const port of getSubgraphPorts(node, 'input_ports')) {
        const value = given(port.name);
        const slot = `${port.innerNodeId}:${port.innerSlot}`;
        if (value) toInner.set(slot, [...toInner.get(slot) ?? [], value]);
      }
      const declared = (params.workflow as Partial<Workflow>).parameters;
      yield* fileInputs({ ...inner, parameters: parameterValues(declared, {}) }, objectInfo, [...path, node.id], toInner);
      continue;
    }

    const hidden = meta?.input_types?.hidden ?? {};
    const canonicalInputNode = isInputNode(node, meta);
    const valueOf = (name: string): unknown => {
      const value = given(name);
      return value && value !== 'link' ? bound(value.value, value.parameters) : undefined;
    };
    if (canonicalInputNode && String(valueOf('source') ?? '').trim().toLowerCase() === 'ncbi') continue;
    const isFilled = (name: string) => given(name) === 'link' || Boolean(valueOf(name));
    const names = new Set([params, widgets, inputs].flatMap(Object.keys));
    for (const key of handed.keys()) if (key.startsWith(`${node.id}:`)) names.add(key.slice(node.id.length + 1));

    for (const name of names) {
      const spec = specs[name];
      const older = canonicalInputNode && !spec && OLDER_SOURCE_KEYS.has(name);
      const folderSource = canonicalInputNode && (name === 'directory' || name === 'dir_path');
      // Input-node source values and declared artifact ports are paths even
      // when an extension is absent.
      const isSource = canonicalInputNode && INPUT_SOURCE_KEYS.has(name) && (older || !(name in hidden));
      const typed = declaredBy(spec?.type);
      // A node saved with its metadata may have it from before the shapes were in there.
      const shape = (objectInfo[node.type] ?? meta)?.files_in_text?.[name];
      const declared: Declared | null = folderSource && typed?.kind !== 'directory' ? { kind: 'directory' }
        : isSource && (!typed || typed.orWord) ? { kind: 'file' }
          : shape ? { ...(typed ?? { kind: 'file', plainText: true }), shape } : typed;
      if (!declared) continue;
      if (older && [...INPUT_SOURCE_KEYS].some(other => !OLDER_SOURCE_KEYS.has(other)
        && (!meta?.input_types || other in specs) && isFilled(other))) continue;
      if (!mayBeShown(name, spec, meta, given)) continue;
      const ports = inputGathers(node, meta, name) ? handedIn(name) : [];
      for (const source of ports.length ? ports : [given(name)]) {
        if (!source || source === 'link') continue;
        const value = bound(source.value, source.parameters);
        if (value === undefined || value === null || value === spec?.default) continue;
        yield { path, node, input: name, value, fromParameter: value !== source.value, ...declared };
      }
    }
  }
}

/** The texts of a value: itself, or those of a list. */
export function textsOf(value: unknown): string[] {
  if (typeof value === 'string') return [value];
  return Array.isArray(value) ? value.flatMap(textsOf) : [];
}

/** The texts at any depth of lists and objects. */
const textsWithin = (value: unknown): string[] => (value && typeof value === 'object' ? Object.values(value).flatMap(textsWithin) : textsOf(value));

/**
 * The whole texts of an input that may name a file. An input for files counts
 * each text, also one that is more than a path: nothing can be sent for it, so
 * the run is refused here. Of plain text only what is one path counts, and the
 * backend's rule names the rest.
 */
export function pathTextsOf({ value, shape, plainText }: Pick<FileInput, 'value' | 'shape' | 'plainText'>): string[] {
  if (!shape) return textsOf(value);
  const texts = shape === 'json' ? textsWithin(value) : textsOf(value);
  if (!plainText) return texts.filter(text => isOnePath(text, shape) || holdsFolder(text));
  return texts.filter(text => holdsFolder(text) && isOnePath(text, shape)
    && (!FILE_OR_DATA.has(shape) || WRITTEN_LIKE_A_FILE.test(text.trim())));
}

/** The top level of a workflow as {@link fileInputs} reads it, for a run with these parameter values. */
export function topLevel(workflow: Workflow, runtimeParameters: Record<string, unknown>): Level {
  return {
    nodes: workflow.nodes || [],
    edges: workflow.edges || [],
    parameters: parameterValues(workflow.parameters, runtimeParameters),
  };
}

// How sure the kind of an artifact is: what the top level says of a path goes
// before what a parameter brings to it, and that before the subgraphs.
const NESTED = 0;
const BY_PARAMETER = 1;
const STATED = 2;

/** Distinct input artifacts. Cloud editor callers also collect uploaded keys
 * so every selected file is bound to server-verified upload provenance. */
export function collectLocalInputArtifacts(
  workflow: Workflow,
  runtimeParameters: Record<string, unknown> = {},
  objectInfo: ObjectInfo = {},
  { includeCloudUploads = false }: { includeCloudUploads?: boolean } = {},
): LocalInputArtifact[] {
  // For each path: whether a place that is sure to mean a file or a folder
  // of the top level names it, and the kind of the surest place that takes
  // only one. A place that takes either decides nothing.
  const out = new Map<string, { atTop: boolean; certain?: { kind: LocalInputArtifactKind; rank: number } }>();
  const add = (value: unknown, declared: Declared, rank: number) => {
    for (const path of pathTextsOf({ value, ...declared })) {
      if (!isLocalPath(path, includeCloudUploads) || (declared.orWord && !looksLikeFile(path))) continue;
      const known = out.get(path) ?? { atTop: false };
      out.set(path, known);
      if (rank !== NESTED && !declared.plainText && !(declared.dottedWord && !holdsFolder(path))) known.atTop = true;
      if (declared.either) continue;
      const { kind } = declared;
      const { certain } = known;
      if (certain && certain.rank === STATED && rank === STATED && certain.kind !== kind) {
        throw new Error(`Cloud input '${path}' is declared as both a file and a directory.`);
      }
      // One path that subgraphs use both ways is the file it can only be.
      if (!certain || rank > certain.rank || (rank === certain.rank && kind === 'file')) known.certain = { kind, rank };
    }
  };
  for (const input of fileInputs(topLevel(workflow, runtimeParameters), objectInfo)) {
    add(input.value, input, input.path.length ? NESTED : input.fromParameter ? BY_PARAMETER : STATED);
  }

  const definitions = new Map((workflow.parameters || []).map(parameter => [parameter.name, String(parameter.type || '')]));
  for (const [name, value] of Object.entries(runtimeParameters)) {
    const declared = declaredBy(definitions.get(name));
    if (declared) add(value, declared, STATED);
  }
  return [...out].map(([path, { atTop, certain }]) => ({
    path, kind: certain?.kind ?? 'directory',
    ...(atTop ? {} : { nested: true as const }), ...(certain ? {} : { either: true as const }),
  }));
}

/** Basename for a workspace path (handles both `/` and `\`). */
export function baseName(path: string): string {
  return path.split(/[\\/]/).pop() || path;
}
