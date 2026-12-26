import { useState, useEffect, useCallback, useRef } from 'react';
import type { InputSpec, ObjectInfo, NodeMetadata } from '../../types';
import { safeValidateObjectInfo } from '../../api/validators';
import { apiGet, ApiError } from '../../api/client';
import { takeObjectInfoRequest } from '../../api/objectInfoPrefetch';
import { logError } from '../../state/logging';
import { normalizeNodeKnowledge } from '../../utils/nodeKnowledge';

function normalizeInputSpec(spec: unknown): InputSpec {
  if (Array.isArray(spec)) {
    const [type, config] = spec;
    const configObj = config && typeof config === 'object' ? config as Record<string, unknown> : {};
    // A tuple type that is ITSELF an array is a COMBO/enum: the array holds the
    // selectable options (ComfyUI convention). Preserve them as `options` and
    // mark the type as COMBO — the old code kept only type[0] and dropped the
    // rest, losing every enum choice.
    if (Array.isArray(type)) {
      return {
        ...configObj,
        type: 'COMBO',
        options: type.map(String),
      } as InputSpec;
    }
    return {
      ...configObj,
      type: String(type || 'STRING'),
    } as InputSpec;
  }
  if (spec && typeof spec === 'object') {
    const raw = spec as Record<string, unknown>;
    return {
      ...raw,
      type: String(raw.type || 'STRING'),
    } as InputSpec;
  }
  return { type: String(spec || 'STRING') };
}

function normalizeInputs(input: unknown): NodeMetadata['input_types'] {
  if (!input || typeof input !== 'object') return {};
  const sections = input as Record<string, unknown>;
  const normalized: NodeMetadata['input_types'] = {};
  for (const section of ['required', 'optional', 'hidden'] as const) {
    const rawSection = sections[section];
    if (!rawSection || typeof rawSection !== 'object') continue;
    normalized[section] = Object.fromEntries(
      Object.entries(rawSection as Record<string, unknown>).map(([name, spec]) => [
        name,
        normalizeInputSpec(spec),
      ]),
    );
  }
  return normalized;
}

function optionalString(value: unknown): string | undefined {
  return value ? String(value) : undefined;
}

function stringList(value: unknown): string[] {
  return Array.isArray(value) ? value.map(String) : [];
}

function normalizeCustomNodePackage(raw: unknown): NodeMetadata['custom_node_package'] | undefined {
  if (!raw || typeof raw !== 'object') return undefined;
  const obj = raw as Record<string, unknown>;
  return {
    name: String(obj.name || ''),
    version: String(obj.version || ''),
    repository: String(obj.repository || ''),
    directory: String(obj.directory || ''),
    entrypoint: String(obj.entrypoint || ''),
    manifest_present: Boolean(obj.manifest_present),
  };
}

function normalizeDeclarativeRuntime(raw: unknown): NodeMetadata['declarative_runtime'] | undefined {
  if (!raw || typeof raw !== 'object') return undefined;
  const obj = raw as Record<string, unknown>;
  if (typeof obj.kind !== 'string') return undefined;
  return {
    kind: obj.kind,
    biotools_accession: optionalString(obj.biotools_accession),
    biotools_uri: optionalString(obj.biotools_uri),
    source_uri: optionalString(obj.source_uri),
    verification: optionalString(obj.verification),
  };
}

function normalizeLifecycle(raw: unknown): NodeMetadata['lifecycle'] | undefined {
  if (!raw || typeof raw !== 'object') return undefined;
  const obj = raw as Record<string, unknown>;
  return {
    status: optionalString(obj.status),
    deprecated: typeof obj.deprecated === 'boolean' ? obj.deprecated : undefined,
    deprecation_message: optionalString(obj.deprecation_message),
    replaced_by: optionalString(obj.replaced_by),
  };
}

function normalizeVersioning(raw: unknown): NodeMetadata['versioning'] | undefined {
  if (!raw || typeof raw !== 'object') return undefined;
  const obj = raw as Record<string, unknown>;
  return {
    current: optionalString(obj.current),
    previous: Array.isArray(obj.previous) ? obj.previous.map(String) : [],
    migrations: Array.isArray(obj.migrations)
      ? obj.migrations
          .filter((migration): migration is Record<string, unknown> => Boolean(migration) && typeof migration === 'object')
          .map((migration) => ({
            ...migration,
            from_version: optionalString(migration.from_version),
            to_version: optionalString(migration.to_version),
            description: optionalString(migration.description),
          }))
      : [],
  };
}

export function normalizeObjectInfo(data: unknown): ObjectInfo {
  if (!data || typeof data !== 'object') return {};
  const entries = Object.entries(data as Record<string, Record<string, unknown>>);
  return Object.fromEntries(entries.map(([key, raw]) => {
    if (raw.input_types) {
      return [key, { ...raw, knowledge: normalizeNodeKnowledge(raw.knowledge) } as unknown as NodeMetadata];
    }
    // Key the registry by the ORIGINAL `key` — that's what WorkflowNode.type
    // references (objectInfo[wn.type]). Re-keying by raw.name diverged the map
    // key from the lookup key (→ meta=null for those nodes) and collided/dropped
    // entries whose `name` matched another entry. `id` keeps raw.name for
    // display/identity.
    const id = String(raw.name || key);
    return [key, {
      id,
      display_name: String(raw.display_name || raw.name || key),
      category: String(raw.category || 'Other'),
      description: raw.description ? String(raw.description) : undefined,
      search_aliases: Array.isArray(raw.search_aliases) ? raw.search_aliases.map(String) : [],
      input_types: normalizeInputs(raw.input),
      older_inputs: raw.older_inputs as NodeMetadata['older_inputs'],
      files_in_text: raw.files_in_text && typeof raw.files_in_text === 'object'
        ? raw.files_in_text as NodeMetadata['files_in_text'] : undefined,
      return_types: Array.isArray(raw.output) ? raw.output.map(String) : [],
      return_names: Array.isArray(raw.output_name) ? raw.output_name.map(String) : [],
      output_node: Boolean(raw.output_node),
      visual_only: Boolean(raw.visual_only),
      experimental: Boolean(raw.experimental),
      version: raw.version ? String(raw.version) : undefined,
      deprecated: Boolean(raw.deprecated),
      deprecation_message: optionalString(raw.deprecation_message),
      replaced_by: optionalString(raw.replaced_by),
      lifecycle: normalizeLifecycle(raw.lifecycle),
      versioning: normalizeVersioning(raw.versioning),
      function: raw.python_class ? String(raw.python_class) : undefined,
      requires_external_tools: stringList(raw.required_executables),
      required_conda_packages: stringList(raw.required_conda_packages),
      required_r_packages: stringList(raw.required_r_packages),
      documentation_url: optionalString(raw.documentation_url),
      citation_dois: stringList(raw.citation_dois),
      citation_urls: stringList(raw.citation_urls),
      citation_text: optionalString(raw.citation_text),
      knowledge: normalizeNodeKnowledge(raw.knowledge),
      builtin: typeof raw.builtin === 'boolean' ? raw.builtin : undefined,
      git_url: optionalString(raw.git_url),
      git_commit: optionalString(raw.git_commit),
      custom_node_package: normalizeCustomNodePackage(raw.custom_node_package),
      declarative_runtime: normalizeDeclarativeRuntime(raw.declarative_runtime),
      registry_origin: raw.registry_origin && typeof raw.registry_origin === 'object'
        ? raw.registry_origin as NodeMetadata['registry_origin'] : undefined,
    } satisfies NodeMetadata];
  }));
}

export const OBJECT_INFO_TIMEOUT_MS = 30_000;

export function useObjectInfo() {
  const [objectInfo, setObjectInfo] = useState<ObjectInfo>({});
  const generatedRef = useRef<ObjectInfo>({});
  const inFlightRef = useRef(new Map<string, Promise<NodeMetadata>>());
  const [loading, setLoading] = useState(true);
  // Surface fetch failures instead of silently leaving the registry empty. An
  // empty registry makes every node resolve `meta=null`, which strips its
  // input/output ports and drops all edges (they have no handles to anchor to)
  // — the graph then looks broken with no error shown. Callers render a retry
  // banner from `error`; we KEEP the last-good map so a transient 401/blip
  // doesn't wipe an already-loaded canvas.
  const [error, setError] = useState<ApiError | Error | null>(null);
  const mounted = useRef(true);
  const requestEpoch = useRef(0);
  const activeRequest = useRef<{ cancel: () => void } | null>(null);

  const refresh = useCallback(async () => {
    if (!mounted.current) return;
    const epoch = ++requestEpoch.current;
    activeRequest.current?.cancel();
    // The first refresh takes over the request the start-up sent.
    const request = takeObjectInfoRequest();
    let cancel!: () => void;
    let timer: ReturnType<typeof setTimeout>;
    const deadline = new Promise<never>((_resolve, reject) => {
      cancel = () => {
        request.abort();
        reject(new DOMException('Node registry request cancelled', 'AbortError'));
      };
      timer = setTimeout(() => {
        reject(new Error('Loading the node registry timed out. Retry the request.'));
        request.abort();
      }, OBJECT_INFO_TIMEOUT_MS);
    });
    activeRequest.current = { cancel };
    const isCurrent = () => mounted.current && requestEpoch.current === epoch;
    setLoading(true);
    setError(null);
    try {
      const data = await Promise.race([request.response, deadline]);
      if (!isCurrent()) return;
      // Shape errors and empty responses must not erase a working registry.
      // Per-node normalization still accepts both supported metadata schemas.
      const validation = safeValidateObjectInfo(data);
      if (!validation.ok) throw validation.error;
      const normalized = normalizeObjectInfo(validation.value);
      if (Object.keys(normalized).length === 0) throw new Error('The node registry response was empty');
      setObjectInfo({ ...normalized, ...generatedRef.current });
      setError(null);
    } catch (err) {
      if (!isCurrent()) return;
      // Do NOT reset objectInfo to {} — keep the last-good registry so an
      // authed reload blip or an anonymous 401 doesn't erase node ports and
      // orphan every edge. Record the error so the UI can prompt sign-in/retry.
      const e = err instanceof Error ? err : new Error(String(err));
      logError('objectInfo.fetch', e);
      setError(e);
    } finally {
      clearTimeout(timer!);
      if (isCurrent()) {
        activeRequest.current = null;
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    mounted.current = true;
    void refresh();
    return () => {
      mounted.current = false;
      requestEpoch.current += 1;
      activeRequest.current?.cancel();
      activeRequest.current = null;
    };
  }, [refresh]);

  const registerNode = useCallback((nodeId: string): Promise<NodeMetadata> => {
    const existing = generatedRef.current[nodeId];
    if (existing) return Promise.resolve(existing);
    const pending = inFlightRef.current.get(nodeId);
    if (pending) return pending;
    const request = apiGet<unknown>(`/object_info/${encodeURIComponent(nodeId)}`)
      .then(raw => {
        const meta = normalizeObjectInfo({ [nodeId]: raw })[nodeId];
        if (!meta || !meta.registry_origin || meta.registry_origin.execution_status !== 'definition_only') {
          throw new Error(`Invalid generated node metadata for ${nodeId}`);
        }
        if (mounted.current) {
          generatedRef.current = { ...generatedRef.current, [nodeId]: meta };
          setObjectInfo(previous => ({ ...previous, [nodeId]: meta }));
        }
        return meta;
      })
      .finally(() => {
        if (inFlightRef.current.get(nodeId) === request) inFlightRef.current.delete(nodeId);
      });
    inFlightRef.current.set(nodeId, request);
    return request;
  }, []);

  return { objectInfo, loading, error, refresh, registerNode };
}
