// The inspector, on the right of the canvas. For one selected node: its
// title (renamed in place), what it is and how its last run went, and three
// tabs: every parameter with its description (InspectorParams), what the tool
// does and needs (InspectorInfo) and what its last run did (InspectorRun).
// Above the parameters stand the links into each input that gathers several
// values, in the order the run uses them (InputLinks).
// For several nodes: how many, and the commands that act on all of them. For
// one frame, and with nothing selected: the nodes as a table of contents
// (WorkflowOutline). It reads the level of the workflow the canvas shows and
// edits it through the canvas's own actions, so an edit here is the same
// undo step and the same collaboration change as on the node.
import '../../styles/ux/inspector.css';
import { useCallback, useEffect, useId, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { useAtom, useAtomValue } from 'jotai';
import { selectAtom } from 'jotai/utils';
import { useTranslation } from 'react-i18next';
import { getCommandContext } from '../../commands/context';
import { CommandButton } from '../../commands/CommandButton';
import { useCommand } from '../../commands/useCommand';
import { ALIGN_MENU_ITEMS } from '../../components/canvas/canvasMenus';
import InlineTitle, { startTitleEdit } from '../../components/canvas/InlineTitle';
import { keptParams, nodeMeta } from '../../components/canvas/model/toGraphNode';
import Icon from '../../components/ui/Icon';
import Menu from '../../components/ui/Menu';
import type { ObjectInfo, WorkflowEdge, WorkflowNode } from '../../types';
import { nodeCategoryDisplayLabel } from '../../utils/nodeCategories';
import { nodeColor } from '../../utils/nodeColor';
import { paramLabel } from '../../utils/paramLabels';
import { isIOPanelNode } from '../../utils/subgraphView';
import { parseColor } from '../../utils/typeColors';
import { requestNodeSelection } from '../canvasInput/createNode';
import { issueSourcesAtom } from '../issues/issuesStore';
import { INSPECTOR_MIN_WIDTH, INSPECTOR_WIDTH } from '../layout/dockLayout';
import { setInspectorWidth } from '../layout/layoutActions';
import { shellLayoutAtom } from '../layout/shellLayout';
import { nodeResultAtomFamily } from '../runFeedback/runResults';
import InputLinks from './InputLinks';
import InspectorInfo from './InspectorInfo';
import InspectorParams, { type ParamLink } from './InspectorParams';
import InspectorRun, { RunStatus } from './InspectorRun';
import WorkflowOutline, { nodeTitle } from './WorkflowOutline';
import {
  INSPECTOR_TABS, canvasLevelAtom, inspectorFocusRequestAtom, inspectorTabAtom, selectedNodeIdsAtom, type InspectorTab,
} from './inspectorState';
import '../../i18n/locales/en-surfaces/inspector';

/** What the inspector reads and does beyond the canvas. */
export interface InspectorHost {
  objectInfo: ObjectInfo;
  /** Select a node or frame and bring it into view. */
  focusNode(nodeId: string): void;
}

export interface InspectorPanelProps {
  host: InspectorHost;
  onClose(): void;
}

const NO_NODES: WorkflowNode[] = [];
const NO_EDGES: WorkflowEdge[] = [];
const NO_PARAMS: Record<string, unknown> = {};

const TAB_TITLES: Record<InspectorTab, string> = {
  parameters: 'inspector.tabs.parameters',
  info: 'inspector.tabs.info',
  run: 'inspector.tabs.run',
};

const sizeAtom = selectAtom(shellLayoutAtom, layout => layout.inspector, (a, b) => a?.width === b?.width && a?.max === b?.max);

// Whether this computer's engine runs the open workflow, and what its
// dependency check found missing there (the issue list reads the same).
const engineAtom = selectAtom(
  issueSourcesAtom,
  sources => ({ local: sources.localHost, report: sources.localHost ? sources.resolveReport : null }),
  (a, b) => a.local === b.local && a.report === b.report,
);

// The newest focus request the panel acted on; kept across mounts, so a panel
// opened later by a selection does not take the caret for an old request.
let handledFocus = 0;

function canvasActions() {
  return getCommandContext()?.canvas?.actions ?? null;
}

function startResize(startX: number, startWidth: number) {
  const onMove = (event: MouseEvent) => setInspectorWidth(startWidth + startX - event.clientX);
  const onUp = () => {
    window.removeEventListener('mousemove', onMove);
    window.removeEventListener('mouseup', onUp);
  };
  window.addEventListener('mousemove', onMove);
  window.addEventListener('mouseup', onUp);
}

function Resizer({ width, max }: { width: number; max: number }) {
  const { t } = useTranslation();
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = event.shiftKey ? 64 : 16;
    if (event.key === 'ArrowLeft') setInspectorWidth(width + step);
    else if (event.key === 'ArrowRight') setInspectorWidth(width - step);
    else if (event.key === 'Home') setInspectorWidth(INSPECTOR_MIN_WIDTH);
    else if (event.key === 'End') setInspectorWidth(max);
    else return;
    event.preventDefault();
  };
  return (
    <div
      className="rail-panel-resizer on-left"
      role="separator"
      aria-label={t('inspector.resize')}
      aria-orientation="vertical"
      aria-valuenow={Math.min(width, max)}
      aria-valuemin={Math.min(INSPECTOR_MIN_WIDTH, max)}
      aria-valuemax={max}
      tabIndex={0}
      onMouseDown={event => startResize(event.clientX, width)}
      onKeyDown={onKeyDown}
    />
  );
}

function Head({ children, onClose }: { children: ReactNode; onClose(): void }) {
  const { t } = useTranslation();
  return (
    <header className="inspector-head">
      <div className="inspector-head-text">{children}</div>
      <button type="button" className="btn btn-icon btn-sm inspector-close" onClick={onClose} aria-label={t('inspector.close')} title={t('inspector.close')}>
        <Icon name="close" size={14} />
      </button>
    </header>
  );
}

function EditableTitle({ node, title }: { node: WorkflowNode; title: string }) {
  const { t } = useTranslation();
  return (
    <div className="inspector-title-row">
      <InlineTitle
        nodeId={node.id}
        where="inspector"
        title={title}
        className="inspector-title"
        onCommit={next => canvasActions()?.setTitle(node.id, next)}
      />
      <button
        type="button"
        className="inspector-rename"
        aria-label={t('inspector.rename', { name: title })}
        title={t('canvas.menu.rename')}
        onClick={() => startTitleEdit(node.id, 'inspector')}
      >
        <Icon name="edit" size={12} />
      </button>
    </div>
  );
}

function RunTabMark({ nodeId }: { nodeId: string }) {
  const result = useAtomValue(nodeResultAtomFamily(nodeId));
  if (!result) return null;
  return <span className={`inspector-status-dot is-${result.stopping ? 'stopping' : result.status}`} aria-hidden="true" />;
}

function NodeView({ node, nodes, edges, host, onClose }: {
  node: WorkflowNode;
  nodes: readonly WorkflowNode[];
  edges: readonly WorkflowEdge[];
  host: InspectorHost;
  onClose(): void;
}) {
  const { t } = useTranslation();
  const id = useId();
  const [tab, setTab] = useAtom(inspectorTabAtom);
  const engine = useAtomValue(engineAtom);
  const tabRefs = useRef<Partial<Record<InspectorTab, HTMLButtonElement | null>>>({});
  const meta = nodeMeta(node, host.objectInfo);
  const title = nodeTitle(node, host.objectInfo);
  const color = node.ui?.color && parseColor(node.ui.color) ? node.ui.color : nodeColor(meta);
  // The links that set a parameter, with the title and output label of where
  // they come from, and how many there are where the input gathers them.
  const linkSignature = JSON.stringify(edges
    .filter(edge => edge.to.node === node.id)
    .map(edge => {
      const source = nodes.find(other => other.id === edge.from.node);
      return [edge.to.input, source ? nodeTitle(source, host.objectInfo) : edge.from.node, paramLabel(edge.from.output)];
    }));
  const links = useMemo(() => {
    const byInput = new Map<string, ParamLink>();
    for (const [input, source, output] of JSON.parse(linkSignature) as [string, string, string][]) {
      byInput.set(input, { node: source, output, count: (byInput.get(input)?.count ?? 0) + 1 });
    }
    return byInput;
  }, [linkSignature]);
  const keptSignature = keptParams(node).join('\n');
  const kept = useMemo(() => (keptSignature ? keptSignature.split('\n') : []), [keptSignature]);
  // The parameter list is memoised: it is drawn again only when the node itself changes.
  const nodeId = node.id;
  const onParam = useCallback((key: string, value: unknown) => canvasActions()?.setParam(nodeId, key, value), [nodeId]);
  const onOrder = useCallback((linkIds: string[]) => canvasActions()?.orderLinks(linkIds), []);
  const onRemoveLink = useCallback((linkId: string) => canvasActions()?.removeEdge(linkId), []);
  const onShowOnNode = useCallback((key: string, shown: boolean) => canvasActions()?.setShownParam(nodeId, key, shown), [nodeId]);

  const choose = (next: InspectorTab) => {
    setTab(next);
    tabRefs.current[next]?.focus();
  };
  const onTabKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const index = INSPECTOR_TABS.indexOf(tab);
    const last = INSPECTOR_TABS.length - 1;
    const next = event.key === 'ArrowRight' ? INSPECTOR_TABS[index === last ? 0 : index + 1]
      : event.key === 'ArrowLeft' ? INSPECTOR_TABS[index === 0 ? last : index - 1]
        : event.key === 'Home' ? INSPECTOR_TABS[0]
          : event.key === 'End' ? INSPECTOR_TABS[last]
            : undefined;
    if (!next) return;
    event.preventDefault();
    choose(next);
  };

  return (
    <>
      <Head onClose={onClose}>
        <span className="inspector-swatch" style={{ background: color }} aria-hidden="true" />
        <div className="inspector-head-lines">
          <EditableTitle node={node} title={title} />
          <div className="inspector-subtitle">
            <span>{meta?.display_name ?? node.type}</span>
            {meta?.category && <span>{nodeCategoryDisplayLabel(meta.category, t, t('nodeLibrary.otherCategory'))}</span>}
            <RunStatus nodeId={node.id} />
          </div>
        </div>
      </Head>
      <div className="inspector-tabs" role="tablist" aria-label={t('inspector.tabs.label')} onKeyDown={onTabKey}>
        {INSPECTOR_TABS.map(name => (
          <button
            key={name}
            ref={element => { tabRefs.current[name] = element; }}
            type="button"
            role="tab"
            id={`${id}-tab-${name}`}
            aria-selected={tab === name}
            aria-controls={`${id}-panel`}
            tabIndex={tab === name ? 0 : -1}
            data-inspector-focus={tab === name && name !== 'parameters' ? '' : undefined}
            onClick={() => setTab(name)}
          >
            {t(TAB_TITLES[name])}
            {name === 'run' && <RunTabMark nodeId={node.id} />}
          </button>
        ))}
      </div>
      <div className="inspector-tabpanel" role="tabpanel" id={`${id}-panel`} aria-labelledby={`${id}-tab-${tab}`}>
        {tab === 'parameters' && (
          <>
            <InputLinks
              key={`links-${node.id}`}
              node={node}
              meta={meta}
              nodes={nodes}
              edges={edges}
              objectInfo={host.objectInfo}
              onOrder={onOrder}
              onRemove={onRemoveLink}
            />
            <InspectorParams
              key={node.id}
              meta={meta}
              params={node.params ?? NO_PARAMS}
              links={links}
              kept={kept}
              onParam={onParam}
              onShowOnNode={onShowOnNode}
            />
          </>
        )}
        {tab === 'info' && <InspectorInfo node={node} meta={meta} resolveReport={engine.report} />}
        {tab === 'run' && <InspectorRun key={node.id} nodeId={node.id} localEngine={engine.local} />}
      </div>
    </>
  );
}

function AlignButton() {
  const { t } = useTranslation();
  const ref = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        ref={ref}
        type="button"
        className="btn btn-sm"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen(value => !value)}
      >
        <Icon name="alignLeft" size={13} /> {t('canvas.toolbar.align')}
      </button>
      {open && <Menu items={ALIGN_MENU_ITEMS} anchorRef={ref} onClose={() => setOpen(false)} label={t('canvas.toolbar.align')} />}
    </>
  );
}

/** A selection command as a button with its icon and its title. */
function ActionButton({ commandId, icon, args, danger, disabled }: {
  commandId: string; icon: string; args?: unknown; danger?: boolean; disabled?: boolean;
}) {
  const { title } = useCommand(commandId);
  return (
    <CommandButton commandId={commandId} args={args} disabled={disabled} className={`btn btn-sm${danger ? ' is-danger' : ''}`}>
      <Icon name={icon} size={13} /> {title}
    </CommandButton>
  );
}

function SelectionView({ nodes, host, onClose }: { nodes: WorkflowNode[]; host: InspectorHost; onClose(): void }) {
  const { t } = useTranslation();
  return (
    <>
      <Head onClose={onClose}>
        <div className="inspector-head-lines">
          <h2 className="inspector-title">{t('inspector.selected', { count: nodes.length })}</h2>
        </div>
      </Head>
      <div className="inspector-scroll inspector-selection">
        <div className="inspector-actions" role="toolbar" aria-label={t('inspector.selectionActions')}>
          <ActionButton commandId="canvas.bypass" icon="bypass" />
          <ActionButton commandId="canvas.mute" icon="mute" />
          <AlignButton />
          {/* Named by a node, Delete acts on the selected nodes, not on links selected beside them.
              A pinned node stays, so with every one pinned it has nothing to do. */}
          <ActionButton
            commandId="canvas.delete"
            icon="trash"
            args={{ nodeId: nodes[0].id }}
            danger
            disabled={nodes.every(node => Boolean(node.ui?.pinned))}
          />
        </div>
        <ul className="inspector-outline-list" aria-label={t('inspector.selectedList')}>
          {nodes.map(node => (
            <li key={node.id}>
              <button
                type="button"
                className="inspector-outline-row"
                title={t('inspector.inspectOne')}
                onClick={() => requestNodeSelection([node.id])}
              >
                <span className="inspector-outline-title">{nodeTitle(node, host.objectInfo)}</span>
              </button>
            </li>
          ))}
        </ul>
      </div>
    </>
  );
}

function FrameView({ frame, nodes, edges, host, onClose }: {
  frame: WorkflowNode;
  nodes: readonly WorkflowNode[];
  edges: readonly WorkflowEdge[];
  host: InspectorHost;
  onClose(): void;
}) {
  const { t } = useTranslation();
  const title = frame.ui?.title || t('canvas.group.defaultName');
  return (
    <>
      <Head onClose={onClose}>
        <span className="inspector-swatch" style={{ background: frame.ui?.color || 'var(--muted)' }} aria-hidden="true" />
        <div className="inspector-head-lines">
          <EditableTitle node={frame} title={title} />
          <div className="inspector-subtitle"><span>{t('inspector.group')}</span></div>
        </div>
      </Head>
      <WorkflowOutline nodes={nodes} edges={edges} objectInfo={host.objectInfo} onFocus={host.focusNode} frameId={frame.id} />
    </>
  );
}

export default function InspectorPanel({ host, onClose }: InspectorPanelProps) {
  const { t } = useTranslation();
  const level = useAtomValue(canvasLevelAtom);
  const selectedIds = useAtomValue(selectedNodeIdsAtom);
  const size = useAtomValue(sizeAtom);
  const focusRequest = useAtomValue(inspectorFocusRequestAtom);
  const panelRef = useRef<HTMLElement>(null);
  const nodes = level?.nodes ?? NO_NODES;
  const edges = level?.edges ?? NO_EDGES;
  const byId = useMemo(() => new Map(nodes.map(node => [node.id, node])), [nodes]);
  const selected = selectedIds
    .map(id => byId.get(id))
    .filter((node): node is WorkflowNode => node !== undefined && !isIOPanelNode(node));
  const single = selected.length === 1 ? selected[0] : undefined;
  const shownId = single?.id ?? '';
  // The shell hands a new host on each of its renders; the memoised outline keeps one callback.
  const hostRef = useRef(host);
  hostRef.current = host;
  const focusNode = useCallback((nodeId: string) => hostRef.current.focusNode(nodeId), []);
  const stableHost = useMemo<InspectorHost>(() => ({ objectInfo: host.objectInfo, focusNode }), [host.objectInfo, focusNode]);

  // A command that opened the panel puts the caret in it, once it shows the
  // node the command named.
  useEffect(() => {
    if (focusRequest.seq <= handledFocus) return;
    if (focusRequest.nodeId && focusRequest.nodeId !== shownId) return;
    handledFocus = focusRequest.seq;
    const panel = panelRef.current;
    const target = panel?.querySelector<HTMLElement>('[data-inspector-focus]')
      ?? panel?.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]');
    (target ?? panel)?.focus({ preventScroll: true });
  }, [focusRequest, shownId, selected.length]);

  let body: ReactNode;
  if (single && single.type === 'group') {
    body = <FrameView frame={single} nodes={nodes} edges={edges} host={stableHost} onClose={onClose} />;
  } else if (single) {
    body = <NodeView node={single} nodes={nodes} edges={edges} host={stableHost} onClose={onClose} />;
  } else if (selected.length > 1) {
    body = <SelectionView nodes={selected} host={stableHost} onClose={onClose} />;
  } else {
    body = (
      <>
        <Head onClose={onClose}>
          <div className="inspector-head-lines">
            <h2 className="inspector-title">{t('inspector.outline.title')}</h2>
            <div className="inspector-subtitle"><span>{t('inspector.outline.hint')}</span></div>
          </div>
        </Head>
        <WorkflowOutline nodes={nodes} edges={edges} objectInfo={host.objectInfo} onFocus={focusNode} />
      </>
    );
  }

  const width = size?.width ?? INSPECTOR_WIDTH;
  return (
    <aside ref={panelRef} className="inspector" aria-label={t('inspector.title')} tabIndex={-1} style={{ width }}>
      {size && <Resizer width={size.width} max={size.max} />}
      {body}
    </aside>
  );
}
