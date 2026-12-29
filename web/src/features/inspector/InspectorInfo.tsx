// The inspector's Info tab: what the node's tool does and what it needs. The
// whole description, the node's type, category and version, its inputs and
// outputs with their types (the colour each type has on the canvas), the
// programs and packages it runs with and whether this computer has them (the
// workflow's resolve report), how to cite it, and its documentation.
import type { MouseEvent } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { typeInWords } from '../../components/canvas/CanvasTooltip';
import Icon from '../../components/ui/Icon';
import type { InputSpec, NodeMetadata, ResolveReport, WorkflowNode } from '../../types';
import { openExternal } from '../../utils/links';
import { nodeCategoryDisplayLabel } from '../../utils/nodeCategories';
import { isInteractiveWidgetSpec } from '../../utils/nodeLayout';
import { resolveNodeOutputs } from '../../utils/nodeOutputs';
import { paramLabel } from '../../utils/paramLabels';
import { isGeneratedRegistryNodeId } from '../../utils/registryNodes';
import { typeColor } from '../../utils/typeColors';
import '../../i18n/locales/en-surfaces/inspector';

export interface InspectorInfoProps {
  node: WorkflowNode;
  meta: NodeMetadata | null;
  /** What the workflow's dependency check found missing on this computer; null when there is none. */
  resolveReport: ResolveReport | null;
}

interface PortRow {
  key: string;
  label: string;
  type: string;
  description: string;
  required: boolean;
}

/** The inputs a link brings data to: everything the node does not edit with a field. */
function inputRows(meta: NodeMetadata | null): PortRow[] {
  const required = meta?.input_types?.required ?? {};
  const entries = new Map<string, InputSpec>([...Object.entries(required), ...Object.entries(meta?.input_types?.optional ?? {})]);
  return [...entries]
    .filter(([, spec]) => !isInteractiveWidgetSpec(spec))
    .map(([key, spec]) => ({
      key,
      label: paramLabel(key, spec),
      type: spec.type,
      description: (spec.description || spec.tooltip || '').trim(),
      required: Object.prototype.hasOwnProperty.call(required, key),
    }));
}

type ToolState = 'missing' | 'present' | 'unknown';

interface ToolRow {
  name: string;
  kind: 'program' | 'package';
  state: ToolState;
}

/** The programs and packages the node needs, and whether the last dependency check found each. */
function toolRows(node: WorkflowNode, meta: NodeMetadata | null, report: ResolveReport | null): ToolRow[] {
  const missing = (items: { name: string; node_types: string[] }[] | undefined, name: string): ToolState => {
    if (!report) return 'unknown';
    return (items ?? []).some(item => item.name === name && item.node_types.includes(node.type)) ? 'missing' : 'present';
  };
  const programs = (meta?.requires_external_tools ?? []).map(name => ({ name, kind: 'program' as const, state: missing(report?.missing_executables, name) }));
  // The check reads programs, not the conda packages that bring them: a
  // package is missing when a missing program of this node comes from it,
  // there when every program of the node is there, else not known.
  const fromPackage = new Set((report?.missing_executables ?? [])
    .filter(item => item.node_types.includes(node.type)).map(item => item.conda_package));
  const packageState = (name: string): ToolState => {
    if (!report) return 'unknown';
    if (fromPackage.has(name)) return 'missing';
    return programs.every(program => program.state === 'present') ? 'present' : 'unknown';
  };
  return [
    ...programs,
    ...(meta?.required_conda_packages ?? []).map(name => ({ name, kind: 'package' as const, state: packageState(name) })),
    ...(meta?.required_r_packages ?? []).map(name => ({ name, kind: 'package' as const, state: missing(report?.missing_r_packages, name) })),
  ];
}

const TOOL_STATE_KEYS: Record<ToolState, string> = {
  missing: 'inspector.info.toolMissing',
  present: 'inspector.info.toolPresent',
  unknown: 'inspector.info.toolUnchecked',
};

function TypeCell({ type, t }: { type: string; t: TFunction }) {
  return (
    <span className="inspector-type">
      <span className="inspector-type-dot" style={{ background: typeColor(type) }} aria-hidden="true" />
      <span>{typeInWords(type, t)}</span>
    </span>
  );
}

function PortTable({ title, rows, t }: { title: string; rows: PortRow[]; t: TFunction }) {
  return (
    <section className="inspector-block">
      <h3 className="inspector-block-title">{title}</h3>
      <table className="inspector-table">
        <thead>
          <tr>
            <th scope="col">{t('inspector.info.name')}</th>
            <th scope="col">{t('inspector.info.type')}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(row => (
            <tr key={row.key}>
              <td>
                <span className="inspector-port-name">{row.label}</span>
                {row.required && <span className="inspector-tag">{t('inspector.info.required')}</span>}
                {row.label !== row.key && <code className="inspector-port-key">{row.key}</code>}
                {row.description && <span className="inspector-port-desc">{row.description}</span>}
              </td>
              <td><TypeCell type={row.type} t={t} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function ExternalLink({ url, children }: { url: string; children: string }) {
  const { t } = useTranslation();
  const open = (event: MouseEvent<HTMLAnchorElement>) => {
    event.preventDefault();
    openExternal(url);
  };
  return (
    <a href={url} target="_blank" rel="noopener noreferrer" onClick={open} aria-label={t('inspector.info.opensInBrowser', { name: children })}>
      <span>{children}</span>
      <Icon name="external" size={11} />
    </a>
  );
}

/** A DOI as its resolver link; one given as a link already is kept. */
function doiUrl(doi: string): string {
  return /^https?:\/\//i.test(doi) ? doi : `https://doi.org/${doi.replace(/^doi:\s*/i, '')}`;
}

export default function InspectorInfo({ node, meta, resolveReport }: InspectorInfoProps) {
  const { t } = useTranslation();
  const inputs = inputRows(meta);
  const outputs = resolveNodeOutputs(meta, node.params ?? {}).map(output => ({
    key: output.name, label: paramLabel(output.name), type: output.type, description: '', required: false,
  }));
  const tools = toolRows(node, meta, resolveReport);
  const referenceOnly = isGeneratedRegistryNodeId(node.type) || meta?.registry_origin?.execution_status === 'definition_only';
  const deprecated = meta?.deprecation_message || meta?.lifecycle?.deprecation_message;
  const dois = meta?.citation_dois ?? [];
  const urls = (meta?.citation_urls ?? []).filter(url => !dois.some(doi => doiUrl(doi) === url));

  return (
    <div className="inspector-scroll inspector-info">
      {meta?.description
        ? <p className="inspector-description">{meta.description}</p>
        : <p className="inspector-empty">{t('inspector.info.noDescription')}</p>}
      {referenceOnly && (
        <p className="inspector-note" role="status">
          {t('registry.definitionOnly')}{meta?.registry_origin?.blockers?.length ? `: ${meta.registry_origin.blockers.join('; ')}` : ''}
        </p>
      )}
      {deprecated && <p className="inspector-note">{deprecated}</p>}

      <dl className="inspector-facts">
        <dt>{t('inspector.info.nodeType')}</dt>
        <dd><code>{node.type}</code></dd>
        {meta?.category && (
          <>
            <dt>{t('inspector.info.category')}</dt>
            <dd>{nodeCategoryDisplayLabel(meta.category, t, t('nodeLibrary.otherCategory'))}</dd>
          </>
        )}
        {meta?.version && (
          <>
            <dt>{t('inspector.info.version')}</dt>
            <dd>{meta.version}</dd>
          </>
        )}
      </dl>

      {inputs.length > 0 && <PortTable title={t('inspector.info.inputs')} rows={inputs} t={t} />}
      {outputs.length > 0 && <PortTable title={t('inspector.info.outputs')} rows={outputs} t={t} />}

      {tools.length > 0 && (
        <section className="inspector-block">
          <h3 className="inspector-block-title">{t('inspector.info.needs')}</h3>
          <ul className="inspector-tools">
            {tools.map(tool => (
              <li key={`${tool.kind}:${tool.name}`} className={`inspector-tool is-${tool.state}`}>
                <code>{tool.name}</code>
                <span className="inspector-tool-kind">{t(tool.kind === 'program' ? 'inspector.info.program' : 'inspector.info.package')}</span>
                {tool.state !== 'unknown' && <span className="inspector-tool-state">{t(TOOL_STATE_KEYS[tool.state])}</span>}
              </li>
            ))}
          </ul>
          {!resolveReport && <p className="inspector-note">{t(TOOL_STATE_KEYS.unknown)}</p>}
        </section>
      )}

      {(dois.length > 0 || urls.length > 0 || meta?.citation_text) && (
        <section className="inspector-block">
          <h3 className="inspector-block-title">{t('inspector.info.citation')}</h3>
          {meta?.citation_text && <p className="inspector-citation">{meta.citation_text}</p>}
          <ul className="inspector-links">
            {dois.map(doi => (
              <li key={doi}>
                <span className="inspector-link-kind">{t('inspector.info.doi')}</span>
                <ExternalLink url={doiUrl(doi)}>{doi.replace(/^https?:\/\/(dx\.)?doi\.org\//i, '')}</ExternalLink>
              </li>
            ))}
            {urls.map(url => <li key={url}><ExternalLink url={url}>{url}</ExternalLink></li>)}
          </ul>
        </section>
      )}

      {meta?.documentation_url && (
        <section className="inspector-block">
          <h3 className="inspector-block-title">{t('inspector.info.documentation')}</h3>
          <ExternalLink url={meta.documentation_url}>{t('inspector.info.openDocumentation')}</ExternalLink>
        </section>
      )}
    </div>
  );
}
