import type {
  NodeUi,
  RunOutput,
  RunSubmissionContext,
  Workflow as WorkflowDocument,
  WorkflowEdge as WorkflowEdgeDocument,
  WorkflowNode as WorkflowNodeDocument,
  WorkflowParameter as WorkflowParameterDocument,
} from '@bionodulo/contract';
import type { Comment } from './collab/types';
import type { NodeKnowledge } from './utils/nodeKnowledge';

export interface DynamicOutputSpec {
  prefix?: string;
  count_input: string;
  default_output?: string;
  type?: string;
}

export interface InputSpec {
  type: string;
  default?: unknown;
  options?: Array<string | number>;
  /** What the step calls its choices, by the stored value as text (choiceText in utils/nodeLayout.ts). */
  option_labels?: Record<string, string>;
  tooltip?: string;
  description?: string;
  min?: number;
  max?: number;
  step?: number;
  label?: string;
  link?: boolean;
  forceInput?: boolean;
  advanced?: boolean;
  multiline?: boolean;
  /** What is typed is a password or a key and hidden on the screen (components/canvas/SecretField.tsx). */
  password?: boolean;
  /** The step accepts an empty text in this required field, so the field does not say "Required" and Issues does not name it. */
  may_be_empty?: boolean;
  /** The input takes the values of several links (utils/inputLinks.ts). */
  multiple?: boolean;
  /**
   * An input step brings this in from outside the workflow, so the input is a
   * port and a path field at once. The catalogue says so by the step's
   * category and the input's type (_brings_in in bionodulo/nodes/node_info.py).
   */
  brings_in?: 'file' | 'folder';
  display?: 'number' | 'slider' | 'default' | 'color';
  accept?: string;
  directory?: boolean;
  displayOptions?: {
    show?: Record<string, unknown | unknown[]>;
  };
  /**
   * `options` are all the input takes only while the inputs named here hold one
   * of these values; with any other value it takes any text (takesFreeText in
   * utils/nodeInputVisibility.ts).
   */
  options_when?: Record<string, unknown | unknown[]>;
  dynamic_outputs?: DynamicOutputSpec;
}

export interface CustomNodePackageProvenance {
  name: string;
  version: string;
  repository: string;
  directory: string;
  entrypoint: string;
  manifest_present: boolean;
}

/** An input a step had under another name, which a saved workflow may still hold (features/workflow/olderInputs.ts). */
export interface OlderInput {
  /** The input that takes its value today. */
  now: string;
  /** What the field held when nobody had set it. */
  default?: unknown;
  /** Values that are written otherwise today: the older word, then today's. */
  words?: Array<[unknown, unknown]>;
  /** Its value counted also over another one in today's input. */
  always?: boolean;
}

export interface NodeMetadata {
  knowledge?: NodeKnowledge;
  id: string;
  display_name: string;
  category: string;
  description?: string;
  search_aliases?: string[];
  input_types?: {
    required?: Record<string, InputSpec>;
    optional?: Record<string, InputSpec>;
    hidden?: Record<string, InputSpec>;
  };
  older_inputs?: Record<string, OlderInput>;
  return_types?: string[];
  return_names?: string[];
  output_node?: boolean;
  inline_preview?: boolean;
  /** The inputs that hold a file inside a longer text, each with the shape of that text (utils/workflowFiles.ts). */
  files_in_text?: Record<string, string>;
  visual_only?: boolean;
  experimental?: boolean;
  /** Why the step's program may not be paid for, as the end of "a program that ..."; a cloud run of it is refused. */
  non_commercial?: string;
  requires_external_tools?: string[];
  required_conda_packages?: string[];
  required_r_packages?: string[];
  documentation_url?: string;
  citation_dois?: string[];
  citation_urls?: string[];
  citation_text?: string;
  version?: string;
  deprecation_message?: string;
  replaced_by?: string;
  lifecycle?: {
    status?: 'active' | 'deprecated' | string;
    deprecated?: boolean;
    deprecation_message?: string;
    replaced_by?: string;
  };
  versioning?: {
    current?: string;
    previous: string[];
    migrations: Array<{
      from_version?: string;
      to_version?: string;
      description?: string;
      [key: string]: unknown;
    }>;
  };
  environment?: string;
  function?: string;
  deprecated?: boolean;
  builtin?: boolean;
  git_url?: string;
  git_commit?: string;
  custom_node_package?: CustomNodePackageProvenance;
  declarative_runtime?: {
    kind: string;
    biotools_accession?: string;
    biotools_uri?: string;
    source_uri?: string;
    verification?: string;
  };
  registry_origin?: {
    accession: string;
    source_snapshot_sha256?: string;
    source_record_sha256?: string;
    reference_url?: string;
    execution_status: string;
    blockers: string[];
  };
}

export interface ObjectInfo {
  [nodeId: string]: NodeMetadata;
}

/**
 * A part of a saved workflow as a tab holds it: the fields the contract
 * declares (contract/index.ts), without the room the contract leaves for keys
 * it does not know, and without null, which the editor never writes.
 */
type Held<T> = { [K in keyof T as string extends K ? never : K]: Exclude<T[K], null> };

/** A node as a tab holds it: its parameters always present, and the catalogue entry the canvas attaches. */
export type WorkflowNode = Omit<Held<WorkflowNodeDocument>, 'params' | 'ui'> & {
  params: Record<string, unknown>;
  ui?: Held<NodeUi>;
  node_info?: NodeMetadata;
};

export type WorkflowEdge = Held<WorkflowEdgeDocument> & {
  /**
   * The place of this link among the links into the same input, kept with the
   * link so that a shared session, a copy and an undo cannot lose it. The
   * engine reads the order of the list, which the editor keeps the same
   * (utils/inputLinks.ts).
   */
  order?: number;
};

export type WorkflowParameter = Held<WorkflowParameterDocument>;

/** A workflow as a tab holds it: the contract's document with the fields every tab is given filled in. */
export type Workflow = Omit<Held<WorkflowDocument>, 'nodes' | 'edges' | 'groups' | 'parameters' | 'comments'>
  & Required<Pick<Held<WorkflowDocument>, 'version' | 'app' | 'name' | 'description' | 'outputs'>>
  & {
    nodes: WorkflowNode[];
    edges: WorkflowEdge[];
    parameters?: WorkflowParameter[];
    /**
     * Collaboration comments, stored flat (threads via parent_id). Persisted with
     * the workflow and synced in real time through the collab Yjs doc when a
     * session is active. `replies` is always empty in storage (derived for UI).
     */
    comments?: Comment[];
    /**
     * Cloud editor: true while the server row for this tab is still being
     * created (optimistic new-tab). The debounced cloud save must skip these —
     * PUTting the client-generated temp id would 404.
     */
    cloudPending?: boolean;
    /** Stable create request UUID for a local cloud draft; never sent in workflow definitions. */
    cloudRequestId?: string;
  };

/**
 * Why a node did not run (or did not finish): an earlier node failed, the run
 * was cancelled or stopped by a restart of the engine, a branch was not taken,
 * or the node is switched off.
 */
export type NodeSkipReason = 'upstream-failed' | 'cancelled' | 'interrupted' | 'inactive-branch' | 'muted' | 'bypassed';

export interface NodeStatus {
  node_id: string;
  status: 'pending' | 'running' | 'cached' | 'completed' | 'error' | 'skipped';
  started_at?: string;
  ended_at?: string;
  error?: string;
  skip_reason?: NodeSkipReason;
  log_url?: string;
  /** The node's type, as the engine reported it with the status. */
  type?: string;
  /** What a bypassed node passed on: each output it filled and the input that filled it. */
  passed?: Record<string, string>;
  /** Outputs a bypassed node left empty. */
  inactive_outputs?: string[];
  /** Why a bypassed node passed nothing on. */
  why_nothing_passed?: string;
  /** A subgraph node: the step inside it that failed last, with the subgraph nodes that hold it, outermost first. */
  failed_inside?: { node_id: string; path: string[] };
  /** A step that is tried again: which attempt it is, of how many, and why the last one failed. */
  attempt?: { number: number; of: number; error: string };
}

/** A node output as the run keeps it: scalars as they came, anything else as capped JSON text. */
export type NodeOutputValue = string | number | boolean | null;

/** One step of a cloud run's start, as the website records it. */
export interface RunStartupStep {
  code: 'sent' | 'looking' | 'trying' | 'waiting' | 'machine' | 'image' | 'image_ready' | 'guard' | 'worker' | 'lost' | 'started';
  /** ISO time. */
  at: string;
  provider?: 'oci' | 'aws';
  region?: string;
  /** A new machine after the run had started. */
  again?: true;
  /** machine: another one had reported before, and the run has not started yet. */
  another?: true;
  /** machine: how long it had been up; image_ready: how long loading took; started: how long the machine took to start, when known. */
  seconds?: number;
  /** Whether the person pays for it. Missing where the run keeps the rule from before, or the website is older: then nothing is said about money. */
  charged?: boolean;
}

export interface RunStartup {
  steps: RunStartupStep[];
  /** Of an ended run: the seconds it waited after its start, for a new machine or until Continue. */
  waited?: number;
  /** By how many milliseconds this computer's clock is ahead of the website's, which the steps' times go by. */
  clockAhead?: number;
}

export interface RunRecord {
  run_id: string;
  workflow_id?: string;
  status: 'pending' | 'running' | 'completed' | 'error' | 'cancelled' | 'dry_run';
  workflow_name: string;
  node_statuses: NodeStatus[];
  node_outputs: Record<string, Record<string, NodeOutputValue>>;
  /** Parameters of each node when the run was submitted, to tell a result from an edited node. */
  node_params_hash?: Record<string, string>;
  /** The links into each node then, and whether it was muted or bypassed. */
  node_links_hash?: Record<string, string>;
  /**
   * These come from the copy of the workflow a cloud run left among its results.
   * The cloud machine put its own file paths into it, so a difference does not
   * say that the workflow was changed since.
   */
  hashes_from_results?: boolean;
  execution_plan: string[];
  /** By step id; a step inside a subgraph by the ids of the subgraphs around it and its own ("sub/plot"). */
  previews: Record<string, string>;
  /** By the same ids: every picture a step left, of which `previews` names one at most. */
  pictures?: Record<string, readonly string[]>;
  /** Which step showed each preview an event told of: its id behind the subgraphs, loop passes and branches it runs in. */
  preview_places?: Record<string, string>;
  /** How often a step took its preview back because it was tried again: the next plot has the same path. */
  preview_retries?: Record<string, number>;
  artifacts: Record<string, string>;
  /** By path, in bytes: the files of an ended run, as its record lists them. */
  file_sizes?: Record<string, number>;
  start_time?: string;
  end_time?: string;
  options?: Record<string, unknown>;
  error?: string;
  /** Monitoring feedback only; never an inferred execution failure. */
  cloud_monitoring_warning?: {
    kind: 'startup-delayed' | 'updates-unavailable';
    message: string;
    last_successful_check_at?: string;
  };
  /** Committed cloud outputs returned by the verified run-output endpoint. */
  cloud_outputs?: RunOutput[];
  /** Only IDs, types and edges captured at submission or a verified executed artifact. */
  cloud_preview_graph?: { nodes: Pick<WorkflowNode, 'id' | 'type'>[]; edges: WorkflowEdge[] };
  /** What the website recorded when the run was submitted; null marks a legacy snapshot whose plan can only be observed in logs. */
  cloud_workflow_context?: RunSubmissionContext | null;
  /** How far the machine of a cloud run is, or was; absent from a website older than the steps. */
  startup?: RunStartup;
  credits_used?: number;
  duration_ms?: number;
}

/**
 * When the editor submits a run by itself: never ('manual'), after an edit
 * ('change'), or when the previous run of the open workflow completes ('instant').
 */
export type QueueMode = 'manual' | 'change' | 'instant';

export interface LogEntry {
  run_id: string;
  node_id: string;
  level: 'info' | 'warn' | 'error' | 'success';
  message: string;
  timestamp: string;
  detail?: string;
}

export interface MissingNode {
  node_type: string;
  git_url: string;
  git_commit: string;
  requirements: string[];
  message: string;
}

export interface MissingExecutable {
  name: string;
  conda_package: string;
  node_types: string[];
  message: string;
  recommended_env?: string;
  category?: string;
}

export interface MissingPackage {
  name: string;
  source: string;
  node_types: string[];
  message: string;
}

export interface MissingRPackage {
  name: string;
  source: string;
  node_types: string[];
  message: string;
  /** False when the workflow's environment does not hold it: the step has to name its conda package, as `message` says. */
  installable?: boolean;
  recommended_env?: string;
}

/** A step that a run would start and that this computer, a Mac, cannot run whatever is installed. */
export interface LinuxOnlyStep {
  /** Inside a subgraph `<subgraph id>/<step id>`. */
  node_id: string;
  node_type: string;
  /** Why, as the class of the step says it (LINUX_ONLY). */
  reason: string;
  /** The whole sentence, in the words of the engine. */
  message: string;
}

export interface ResolveReport {
  missing_nodes: MissingNode[];
  missing_executables: MissingExecutable[];
  missing_packages: MissingPackage[];
  missing_r_packages: MissingRPackage[];
  linux_only_steps?: LinuxOnlyStep[];
  required_packages: string[];
  env_id: string;
  env_ready: boolean;
  /** Backend execution policy; absent on older servers that require env_ready. */
  execution_ready?: boolean;
  /** Every step can run but those in linux_only_steps. */
  rest_ready?: boolean;
  installable: boolean;
  /** The platform of this Mac when only the installation finds out whether every tool exists for it; empty otherwise. */
  own_platform?: string;
  /** What the solver refused for this Mac: a tool alone does not exist for it, several in one group exclude each other. */
  refused_tools?: string[][];
  errors: string[];
  has_issues: boolean;
  summary: string;
}

export interface InstallJobStatus {
  job_id: string;
  status: string;
  total_steps: number;
  completed_steps: number;
  current_step: string;
  message: string;
  errors: string[];
  /** As in ResolveReport, once the installation failed because of it. */
  refused_tools?: string[][];
  percent: number;
}

export interface TemplateInfo {
  id: string;
  name: string;
  description: string;
  category: string;
  tags: string[];
  tools: string[];
  preview_steps?: string[];
  node_count: number;
  filename: string;
}

export interface HostCheck {
  available: boolean;
  path: string | null;
  required: boolean;
  auto_installable: boolean;
  description: string;
}

export interface HostStatus {
  ready: boolean;
  checks: Record<string, HostCheck>;
  missing_required: string[];
  missing_optional: string[];
  message: string;
}
