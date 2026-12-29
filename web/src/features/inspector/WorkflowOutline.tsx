// The workflow as a table of contents, which the inspector shows with
// nothing selected (and, for one frame selected, the nodes in that frame):
// the nodes in the order they run, under the frame they belong to, each with
// the state of its last run and its title. Nodes of one title ("String"
// fifteen times) are told apart by a short preview of their value. Notes,
// reroute dots and frames do not run, so they are not rows (and not counted,
// as in the status pill). A filter narrows the list; a press on a row selects
// that node and brings it into view.
import { memo, useMemo, useState, type Ref } from 'react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import Icon from '../../components/ui/Icon';
import type { ObjectInfo, WorkflowEdge, WorkflowNode } from '../../types';
import { isDrawingOnly } from '../../utils/drawingOnly';
import { redactSecrets } from '../../utils/redaction';
import { isIOPanelNode } from '../../utils/subgraphView';
import { nodeResultAtomFamily } from '../runFeedback/runResults';
import { runNodeStateLabel } from '../runs/runDetail';
import '../../i18n/locales/en-surfaces/inspector';

/**
 * The nodes in the order the engine runs them: a node after every node that
 * feeds it, and otherwise in the order the workflow lists them. Nodes on a
 * loop, which never runs, come last in that order.
 */
export function executionOrder(nodes: readonly WorkflowNode[], edges: readonly WorkflowEdge[]): WorkflowNode[] {
  const byId = new Map(nodes.map(node => [node.id, node]));
  const waiting = new Map(nodes.map(node => [node.id, 0]));
  const next = new Map<string, string[]>();
  for (const edge of edges) {
    const from = edge.from.node;
    const to = edge.to.node;
    if (from === to || !byId.has(from) || !byId.has(to)) continue;
    next.set(from, [...(next.get(from) ?? []), to]);
    waiting.set(to, (waiting.get(to) ?? 0) + 1);
  }
  const queue = nodes.filter(node => waiting.get(node.id) === 0).map(node => node.id);
  const order: WorkflowNode[] = [];
  const placed = new Set<string>();
  for (let index = 0; index < queue.length; index += 1) {
    const id = queue[index];
    placed.add(id);
    order.push(byId.get(id)!);
    for (const target of next.get(id) ?? []) {
      const left = (waiting.get(target) ?? 0) - 1;
      waiting.set(target, left);
      if (left === 0) queue.push(target);
    }
  }
  return order.concat(nodes.filter(node => !placed.has(node.id)));
}

/** A node the outline lists: one that runs, not a frame, a note, a reroute dot or a subgraph's boundary panel. */
function listed(node: WorkflowNode): boolean {
  return !isDrawingOnly(node) && !isIOPanelNode(node);
}

export function nodeTitle(node: WorkflowNode, objectInfo: ObjectInfo): string {
  return node.ui?.title || objectInfo[node.type]?.display_name || node.node_info?.display_name || node.type;
}

/** How long a value preview may be before it is cut. */
const PREVIEW_CHARS = 28;
/** A text that is one path ("data/egfp.fasta", "C:\reads\a.fq"): shown by its last part. */
const PATH = /^\S*[\\/]\S+$/;

/**
 * The first value the node holds, short: a parameter in the catalogue's
 * order (required ones first) with a text, number or yes/no stored; a path
 * is shown by its file name. Empty when the node holds none.
 */
export function valuePreview(node: WorkflowNode, objectInfo: ObjectInfo): string {
  const params = node.params ?? {};
  // What the one secret rule masks (a password, a token, a header that
  // carries one) is never previewed, not even its start.
  const masked = redactSecrets(params) as Record<string, unknown>;
  const meta = objectInfo[node.type] ?? node.node_info;
  const specs = { ...meta?.input_types?.required, ...meta?.input_types?.optional };
  for (const key of new Set([...Object.keys(specs), ...Object.keys(params)])) {
    const value = params[key];
    if (typeof value !== 'string' && typeof value !== 'number' && typeof value !== 'boolean') continue;
    if (masked[key] !== value || specs[key]?.password) continue;
    let text = String(value).replace(/\s+/g, ' ').trim();
    if (!text) continue;
    const type = specs[key]?.type;
    if (type === 'FILE' || type === 'DIRECTORY' || PATH.test(text)) text = text.split(/[\\/]/).filter(Boolean).pop() ?? text;
    return text.length > PREVIEW_CHARS ? `${text.slice(0, PREVIEW_CHARS - 1)}…` : text;
  }
  return '';
}

/** The titles that more than one of `nodes` has. */
function sharedTitles(nodes: readonly WorkflowNode[], objectInfo: ObjectInfo): Set<string> {
  const seen = new Map<string, number>();
  for (const node of nodes) {
    const title = nodeTitle(node, objectInfo);
    seen.set(title, (seen.get(title) ?? 0) + 1);
  }
  return new Set([...seen].filter(([, count]) => count > 1).map(([title]) => title));
}

export interface OutlineSection {
  /** The frame, or null for the nodes in no frame. */
  frame: WorkflowNode | null;
  /** The frame's title, with the frames around it ("Reads › Trimming"). */
  heading: string;
  nodes: WorkflowNode[];
}

/**
 * The listed nodes in execution order, in one section per frame (ordered by
 * the first node of each to run) and one for the nodes in no frame; a frame
 * with no node comes last. With `withinFrame`, only the nodes in that frame
 * and the frames inside it.
 */
export function outlineSections(nodes: readonly WorkflowNode[], edges: readonly WorkflowEdge[], withinFrame?: string): OutlineSection[] {
  const byId = new Map(nodes.map(node => [node.id, node]));
  const frameOf = (node: WorkflowNode): WorkflowNode | null => {
    const parent = node.parentId ? byId.get(node.parentId) : undefined;
    return parent?.type === 'group' ? parent : null;
  };
  const inside = (node: WorkflowNode): boolean => {
    if (!withinFrame) return true;
    for (let frame = frameOf(node), steps = 0; frame && steps < nodes.length; frame = frameOf(frame), steps += 1) {
      if (frame.id === withinFrame) return true;
    }
    return false;
  };
  const heading = (frame: WorkflowNode): string => {
    const titles: string[] = [];
    for (let current: WorkflowNode | null = frame, steps = 0; current && steps < nodes.length; current = frameOf(current), steps += 1) {
      if (current.id === withinFrame) break;
      titles.unshift(current.ui?.title || current.id);
    }
    return titles.join(' › ');
  };
  const sections = new Map<string, OutlineSection>();
  for (const node of executionOrder(nodes, edges)) {
    if (!listed(node) || !inside(node)) continue;
    const frame = frameOf(node);
    const counted = frame && frame.id !== withinFrame ? frame : null;
    const key = counted?.id ?? '';
    const section = sections.get(key) ?? { frame: counted, heading: counted ? heading(counted) : '', nodes: [] };
    section.nodes.push(node);
    sections.set(key, section);
  }
  for (const frame of nodes) {
    if (frame.type === 'group' && frame.id !== withinFrame && inside(frame) && !sections.has(frame.id)) {
      sections.set(frame.id, { frame, heading: heading(frame), nodes: [] });
    }
  }
  return [...sections.values()];
}

/**
 * A node of the outline: the state of its last run as a dot, its title and
 * what it is, or, for a title other rows share, a preview of its value.
 */
function OutlineRow({ node, objectInfo, onFocus, preview }: {
  node: WorkflowNode;
  objectInfo: ObjectInfo;
  onFocus(nodeId: string): void;
  preview: string;
}) {
  const { t } = useTranslation();
  const result = useAtomValue(nodeResultAtomFamily(node.id));
  const state = result ? (result.stopping ? 'stopping' : result.status) : null;
  const stateLabel = state ? runNodeStateLabel(t, state) : t('inspector.outline.notRun');
  const title = nodeTitle(node, objectInfo);
  const kind = objectInfo[node.type]?.display_name ?? node.node_info?.display_name;
  const aside = preview || (kind && kind !== title ? kind : '');
  return (
    <li>
      <button
        type="button"
        className="inspector-outline-row"
        data-node={node.id}
        aria-label={t('inspector.outline.row', { title: preview ? `${title} ${preview}` : title, state: stateLabel })}
        onClick={() => onFocus(node.id)}
      >
        <span className={`inspector-status-dot is-${state ?? 'none'}`} title={stateLabel} aria-hidden="true" />
        <span className="inspector-outline-title">{title}</span>
        {aside && <span className={preview ? 'inspector-outline-kind is-value' : 'inspector-outline-kind'} title={aside}>{aside}</span>}
      </button>
    </li>
  );
}

export interface WorkflowOutlineProps {
  nodes: readonly WorkflowNode[];
  edges: readonly WorkflowEdge[];
  objectInfo: ObjectInfo;
  /** Select a node or frame and bring it into view. */
  onFocus(nodeId: string): void;
  /** List only what is inside this frame. */
  frameId?: string;
  filterRef?: Ref<HTMLInputElement>;
}

function WorkflowOutline({ nodes, edges, objectInfo, onFocus, frameId, filterRef }: WorkflowOutlineProps) {
  const { t } = useTranslation();
  const [query, setQuery] = useState('');
  const sections = useMemo(() => outlineSections(nodes, edges, frameId), [nodes, edges, frameId]);
  const previews = useMemo(() => {
    const listedNodes = sections.flatMap(section => section.nodes);
    const shared = sharedTitles(listedNodes, objectInfo);
    return new Map(listedNodes
      .filter(node => shared.has(nodeTitle(node, objectInfo)))
      .map(node => [node.id, valuePreview(node, objectInfo)]));
  }, [sections, objectInfo]);
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const matches = (text: string) => words.every(word => text.toLowerCase().includes(word));
  // A frame whose title matches keeps all its nodes.
  const shown = words.length === 0 ? sections : sections
    .map(section => (matches(section.heading) ? section : {
      ...section,
      nodes: section.nodes.filter(node => matches(
        `${nodeTitle(node, objectInfo)} ${previews.get(node.id) ?? ''} ${objectInfo[node.type]?.display_name ?? ''} ${node.type}`,
      )),
    }))
    .filter(section => section.nodes.length > 0 || (section.frame !== null && matches(section.heading)));
  const nodeCount = sections.reduce((sum, section) => sum + section.nodes.length, 0);
  const frameCount = sections.filter(section => section.frame).length;
  // Among groups, the nodes in none have a heading too, so they do not read as the end of the group above.
  const looseHeading = frameCount > 0;

  return (
    <div className="inspector-outline">
      <div className="inspector-search">
        <Icon name="search" size={13} />
        <input
          ref={filterRef}
          type="search"
          data-inspector-focus=""
          placeholder={t('inspector.outline.filterPlaceholder')}
          aria-label={t('inspector.outline.filterLabel')}
          value={query}
          onChange={event => setQuery(event.target.value)}
          onKeyDown={event => {
            if (event.key === 'Escape' && query) {
              event.preventDefault();
              setQuery('');
            }
          }}
        />
      </div>
      <p className="inspector-outline-count">
        {t('inspector.outline.nodes', { count: nodeCount })} · {t('inspector.outline.groups', { count: frameCount })}
      </p>
      <div className="inspector-scroll" role="region" aria-label={t('inspector.outline.listLabel')} tabIndex={-1}>
        {nodeCount === 0 && frameCount === 0 && <p className="inspector-empty">{t('inspector.outline.empty')}</p>}
        {words.length > 0 && shown.length === 0 && (
          <p className="inspector-empty" role="status">{t('inspector.outline.noMatch', { query: query.trim() })}</p>
        )}
        {shown.map(section => (
          <section key={section.frame?.id ?? ''} className="inspector-outline-section" data-frame={section.frame?.id}>
            {section.frame && (
              <h3 className="inspector-outline-frame">
                <button
                  type="button"
                  onClick={() => onFocus(section.frame!.id)}
                  aria-label={t('inspector.outline.group', { name: section.heading, count: section.nodes.length })}
                  title={t('inspector.outline.showFrame', { name: section.heading })}
                >
                  <span
                    className="inspector-outline-swatch"
                    style={{ background: section.frame.ui?.color || 'var(--muted)' }}
                    aria-hidden="true"
                  />
                  <span className="inspector-outline-frame-title">{section.heading}</span>
                  <span className="inspector-section-count">{section.nodes.length}</span>
                </button>
              </h3>
            )}
            {!section.frame && looseHeading && (
              <h3 className="inspector-outline-frame is-loose">
                <span className="inspector-outline-loose">
                  <span className="inspector-outline-frame-title">{t('inspector.outline.ungrouped')}</span>
                  <span className="inspector-section-count">{section.nodes.length}</span>
                </span>
              </h3>
            )}
            {section.frame && section.nodes.length === 0 && !words.length && (
              <p className="inspector-outline-empty">{t('inspector.outline.emptyFrame')}</p>
            )}
            {section.nodes.length > 0 && (
              <ol className="inspector-outline-list">
                {section.nodes.map(node => (
                  <OutlineRow key={node.id} node={node} objectInfo={objectInfo} onFocus={onFocus} preview={previews.get(node.id) ?? ''} />
                ))}
              </ol>
            )}
          </section>
        ))}
      </div>
    </div>
  );
}

export default memo(WorkflowOutline);
