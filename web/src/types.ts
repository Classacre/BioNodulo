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
  options?: string[];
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
  display?: 'number' | 'slider' | 'default' | 'color';
  accept?: string;
  directory?: boolean;
  displayOptions?: {
    show?: Record<string, unknown | unknown[]>;
  };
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
  return_types?: string[];
  return_names?: string[];
  output_node?: boolean;
  inline_preview?: boolean;
  visual_only?: boolean;
  experimental?: boolean;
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

export interface WorkflowNode {
  id: string;
  type: string;
  position: [number, number];
  params: Record<string, unknown>;
  node_info?: NodeMetadata;
  // Optional parent reference. Today reroutes use it to inherit the group
  // of the edge they were inserted on so move/select operations on the
  // group also move the reroute. Subgraph nodes can use the same field.
  parentId?: string;
  ui?: {
    title?: string;
    color?: string;
    shape?: 'round' | 'box' | 'card';
    collapsed?: boolean;
    previewCollapsed?: boolean;
    pinned?: boolean;
    muted?: boolean;
    bypassed?: boolean;
    output?: boolean;
    /** Parameters an older editor gave a connection point ("Add input").
     *  Every parameter has one now, so the editor reads past this and never
     *  writes it; saved workflows keep it, and the export converters read it. */
    promotedInputs?: string[];
    /** How far the parameters a node hides are opened: those under "N more", or those and "Advanced". */
    paramsExpanded?: 'more' | 'all';
    /** Parameters the user keeps on the node whatever their value. */
    shownParams?: string[];
    width?: number;
    height?: number;
    validation?: {
      outputs?: Record<string, {
        enabled?: boolean;
        expected_format?: string;
        min_size_bytes?: number;
        max_size_bytes?: number;
        required_fields?: string;
        min_records?: number;
        checksum_expected?: string;
        fail_on_error?: boolean;
      }>;
    };
  };
}

export interface WorkflowEdge {
  id: string;
  from: { node: string; output: string };
  to: { node: string; input: string };
}

export interface WorkflowGroup {
  id: string;
  name: string;
  position: [number, number];
  width: number;
  height: number;
  color: string;
  collapsed: boolean;
  selected?: boolean;
}

export interface WorkflowParameter {
  name: string;
  type: string;
  required?: boolean;
  default?: unknown;
  value?: unknown;
  description?: string;
}

export interface Workflow {
  id?: string;
  version: string;
  app: string;
  name: string;
  description: string;
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
  groups: WorkflowGroup[];
  outputs: Record<string, string>;
  environment?: Record<string, unknown>;
  dependencies?: Record<string, string>;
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
}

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
}

/** A node output as the run keeps it: scalars as they came, anything else as capped JSON text. */
export type NodeOutputValue = string | number | boolean | null;

/** Server-owned submission metadata, independent of later saved-graph edits. */
export interface CloudRunContext {
  schemaVersion: 1;
  workflowName: string | null;
  executionNodeIds: string[] | null;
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
  execution_plan: string[];
  previews: Record<string, string>;
  artifacts: Record<string, string>;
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
  cloud_outputs?: CloudRunOutput[];
  /** Only IDs, types and edges captured at submission or a verified executed artifact. */
  cloud_preview_graph?: { nodes: Pick<WorkflowNode, 'id' | 'type'>[]; edges: WorkflowEdge[] };
  /** Null marks a legacy snapshot whose plan can only be observed in logs. */
  cloud_workflow_context?: CloudRunContext | null;
  credits_used?: number;
  duration_ms?: number;
}

/**
 * When the editor submits a run by itself: never ('manual'), after an edit
 * ('change'), or when the previous run of the open workflow completes ('instant').
 */
export type QueueMode = 'manual' | 'change' | 'instant';

export interface CloudRunOutput {
  key: string;
  name: string;
  size: number;
  sha256: string;
  contentType?: string;
  url: string;
}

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
  recommended_env?: string;
}

export interface ResolveReport {
  missing_nodes: MissingNode[];
  missing_executables: MissingExecutable[];
  missing_packages: MissingPackage[];
  missing_r_packages: MissingRPackage[];
  required_packages: string[];
  env_id: string;
  env_ready: boolean;
  /** Backend execution policy; absent on older servers that require env_ready. */
  execution_ready?: boolean;
  installable: boolean;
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
