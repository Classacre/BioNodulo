// Native React Flow custom node for the BioNodulo workflow canvas.
//
// A header (title, chips, the eye that lists its results, run badge) plus one row per
// input/output port, each carrying a native <Handle> whose id IS the port name —
// so edges map 1:1 to WorkflowEdge.from.output / to.input. What can be done
// with a selected node is in the canvas's one selection toolbar; the title is
// renamed in place. The body holds the parameter controls (NodeWidgets), the
// run result and the inline output preview; a remote-input download draws a
// bar along the top edge. Comment pins and collaborator cursors are canvas
// overlays, not part of the node.
//
// Every port carries the colour of its data type and the attributes the
// canvas reads it by (data-port, data-type): the drag feedback dims the ports
// a link does not fit, and the canvas tooltip describes a port, the title and
// a parameter, so none of them has a native title of its own. An input that
// keeps several links (data-gathers) is an upright pill. Port labels read
// as words and share their rows as portLabels lays out; the tooltip has a cut
// one whole. A port that needs a link before the workflow can run has a red
// ring (data-issue) and the header a mark, from the issue list.
import '../../styles/ux/selection.css';
import '../../styles/ux/ports.css';
import { memo, useContext, useEffect, useRef, type CSSProperties } from 'react';
import { Handle, Position, NodeResizer, useUpdateNodeInternals, type NodeProps } from '@xyflow/react';
import { useTranslation } from 'react-i18next';
import { atom, useAtom, useAtomValue } from 'jotai';
import { cloudNodeOutputsAtom } from '../../state/cloudPreview';
import { canvasRunAtom, nodeStatusAtomFamily } from '../../state/runs';
import { notifyCodeLoadFailure } from '../../utils/codeLoadNotice';
import { NODE_HEADER_H, NODE_PIN_H } from '../../utils/nodeLayout';
import Icon from '../ui/Icon';
import type { GraphNode } from './canvasModel';
import { BioNodeActionsContext } from './bioNodeActions';
import InlineTitle from './InlineTitle';
import NodeWidgets from './NodeWidgets';
import NodeDownloadBar from './NodeDownloadBar';
import { isGeneratedRegistryNodeId } from '../../utils/registryNodes';
import { sameParamLayers } from '../../utils/paramVisibility';
import { portColorVars, textColorOn } from '../../utils/typeColors';
import NodeRunBadge from '../../features/runFeedback/NodeRunBadge';
import NodeIssueMark, { useNodeIssueInputs } from '../../features/issues/NodeIssueMark';
import { portLabel, usePortColumns } from './portLabels';

interface BioNodeData extends Record<string, unknown> {
  g: GraphNode;
  categoryLabel: string;
  missingDependency: boolean;
}

type Port = GraphNode['inputs'][number];

/** What every port handle carries: its colour and how the canvas finds it. */
function portProps(direction: 'in' | 'out', port: { name: string; type: string; gathers?: boolean }, style?: CSSProperties) {
  return {
    style: { ...style, ...portColorVars(port.type) } as CSSProperties,
    'data-port': `${direction}:${port.name}`,
    'data-type': port.type,
    'data-gathers': port.gathers ? '' : undefined,
  };
}

// A collapsed node hides its body, so its ports are pinned to the header.
const HEADER_PIN: CSSProperties = { top: NODE_HEADER_H / 2 };

function BioNodeComponent({ id, data, selected }: NodeProps) {
  const { t } = useTranslation();
  const actions = useContext(BioNodeActionsContext);
  const { g, categoryLabel, missingDependency } = data as BioNodeData;
  // This node's own run status, so a status change re-renders only the nodes
  // whose status changed instead of rebuilding every node on the canvas.
  // A muted or bypassed node does not run, so it shows no status at all.
  const runStatus = useAtomValue(nodeStatusAtomFamily(g.id));
  const inactive = g.muted || g.bypassed;
  const status = inactive ? undefined : runStatus;
  const issueInputs = useNodeIssueInputs(id);
  const referenceOnly = isGeneratedRegistryNodeId(g.type)
    || g.meta?.registry_origin?.execution_status === 'definition_only';
  // The title and the icons of the header are dark on a light colour, white on a dark one.
  const headerText = textColorOn(g.color);
  const updateNodeInternals = useUpdateNodeInternals();
  const handleKey = JSON.stringify([
    g.collapsed, g.linkedParams,
    g.inputs.map(port => port.name), g.outputs.map(port => port.name),
    g.headerInputs?.map(port => port.name), g.headerOutputs?.map(port => port.name),
  ]);
  const previousHandleKey = useRef(handleKey);
  const ioRef = useRef<HTMLDivElement>(null);
  usePortColumns(ioRef, g.inputs.map(port => portLabel(g, port.name, 'in')), g.outputs.map(port => portLabel(g, port.name, 'out')), g.width);
  useEffect(() => {
    // The canvas keeps React Flow's handle bounds across edits, and a handle
    // that appears or moves without resizing the node (a header-only port, an
    // input dot on an existing widget row) is invisible to its ResizeObserver.
    // Refresh the bounds whenever the set of handles changes.
    if ((g.headerInputs?.length || g.headerOutputs?.length) || previousHandleKey.current !== handleKey) {
      updateNodeInternals(id);
    }
    previousHandleKey.current = handleKey;
  }, [id, handleKey, g.headerInputs?.length, g.headerOutputs?.length, updateNodeInternals]);

  // Reroute: a bare pass-through dot with a single in/out handle, both in the
  // type of the link through it.
  if (g.type === 'reroute') {
    const input = g.inputs[0] ?? { name: 'input', type: '', connected: false };
    const output = g.outputs[0] ?? { name: 'output', type: '', connected: false };
    return (
      <div
        className={`bio-node bio-node-reroute ${selected ? 'selected' : ''}`}
        style={{ width: g.width, height: g.height, background: g.color }}
        data-node-title=""
      >
        <Handle type="target" position={Position.Left} id="input"
          className={`bio-handle bio-handle-in${input.connected ? ' connected' : ''}`} {...portProps('in', input)} />
        <Handle type="source" position={Position.Right} id="output"
          className={`bio-handle bio-handle-out${output.connected ? ' connected' : ''}`} {...portProps('out', output)} />
      </div>
    );
  }

  return (
    <div
      className={[
        'bio-node',
        `bio-node-shape-${g.shape}`,
        selected ? 'selected' : '',
        g.muted ? 'muted' : '',
        g.bypassed ? 'bypassed' : '',
        missingDependency ? 'missing-dep' : '',
        status === 'running' ? 'running' : '',
        g.collapsed ? 'bio-node-collapsed' : '',
        g.visualOnly && g.type === 'note' && g.height > NODE_HEADER_H && !g.collapsed ? 'bio-node-note-fixed' : '',
        g.isSubgraph ? 'bio-node-subgraph' : '',
        g.pinned ? 'pinned' : '',
      ].filter(Boolean).join(' ')}
      style={{ ['--bio-node-color' as string]: g.color }}
      data-node-id={g.id}
      data-status={status ?? ''}
      data-category={categoryLabel}
    >
      <NodeDownloadBar nodeId={g.id} />

      {/* Native drag-to-resize handles — only for real (non-note) nodes, only
          while selected and never on a pinned node. Commit the final size back
          to the workflow on end. */}
      {!g.visualOnly && (
        <NodeResizer
          isVisible={selected && !g.pinned}
          minWidth={140}
          minHeight={56}
          onResizeEnd={(_e, params) => actions?.resize(id, Math.round(params.width), Math.round(params.height))}
        />
      )}

      <div className="bio-node-header" data-text={headerText === '#ffffff' ? 'light' : 'dark'}
        style={{ height: NODE_HEADER_H, background: g.color, color: headerText }}>
        {g.isSubgraph && <span className="bio-node-subgraph-chip">{t('canvas.subgraphChip')}</span>}
        {referenceOnly && <span className="bio-node-subgraph-chip" title={t('registry.definitionOnly')}>{t('registry.referenceChip')}</span>}
        <InlineTitle nodeId={id} title={g.title} className="bio-node-title" canvasTooltip onCommit={title => actions?.setTitle(id, title)} />
        {g.muted && <span className="bio-node-state-chip is-muted">{t('canvas.state.muted')}</span>}
        {g.bypassed && <span className="bio-node-state-chip is-bypassed">{t('canvas.state.bypassed')}</span>}
        {!g.visualOnly && <LoadedResultMenu nodeId={g.id} title={g.title} />}
        {g.pinned && (
          <span className="bio-node-flag" role="img" aria-label={t('canvas.state.pinned')} title={t('canvas.state.pinned')}>
            <Icon name="lock" size={11} />
          </span>
        )}
        {!g.visualOnly && <NodeIssueMark nodeId={id} />}
        {!g.visualOnly && <NodeRunBadge nodeId={g.id} inactive={inactive} />}
      </div>

      {!g.visualOnly && <>
        {g.headerInputs?.map(port => (
          <Handle key={`header-in-${port.name}`} type="target" position={Position.Left} id={port.name}
            className="bio-handle bio-handle-in connected" {...portProps('in', port, HEADER_PIN)}
            aria-label={port.name} data-implicit-port={port.name} />
        ))}
        {g.headerOutputs?.map(port => (
          <Handle key={`header-out-${port.name}`} type="source" position={Position.Right} id={port.name}
            className="bio-handle bio-handle-out connected" {...portProps('out', port, HEADER_PIN)}
            aria-label={port.name} data-implicit-port={port.name} />
        ))}
      </>}

      {/* Note nodes are a text card; collapsed nodes hide their body. Every real
          port still gets a <Handle> so edges stay anchored — collapsed handles
          are pinned to the header centre via CSS. */}
      {g.visualOnly && g.type === 'note' && !g.collapsed ? (
        <div className="bio-node-note-body nodrag nowheel">{String(g.params?.text ?? '')}</div>
      ) : !g.visualOnly && !g.collapsed ? (
        <>
        <div className="bio-node-io" ref={ioRef}>
          <div className="bio-node-inputs">
            {g.inputs.map(input => (
              <div className="bio-node-port bio-node-port-in" key={`in-${input.name}`} style={{ height: NODE_PIN_H }}>
                <Handle
                  type="target"
                  position={Position.Left}
                  id={input.name}
                  className={`bio-handle bio-handle-in ${input.connected ? 'connected' : ''}`}
                  {...portProps('in', input)} data-issue={issueInputs.has(input.name) ? '' : undefined}
                />
                <span className="bio-node-port-label">{portLabel(g, input.name, 'in')}</span>
              </div>
            ))}
          </div>
          <div className="bio-node-outputs">
            {g.outputs.map(output => (
              <div className="bio-node-port bio-node-port-out" key={`out-${output.name}`} style={{ height: NODE_PIN_H }}>
                <span className="bio-node-port-label">{portLabel(g, output.name, 'out')}</span>
                <Handle
                  type="source"
                  position={Position.Right}
                  id={output.name}
                  className={`bio-handle bio-handle-out ${output.connected ? 'connected' : ''}`}
                  {...portProps('out', output)}
                />
              </div>
            ))}
          </div>
        </div>
        {g.paramLayers && (
          <NodeWidgets nodeId={id} meta={g.meta} params={g.params} linked={g.linkedParams}
            layers={g.paramLayers} expanded={g.paramsExpanded} />
        )}
        <LoadedResults viewId={id} nodeId={g.id} />
        </>
      ) : g.collapsed && !g.visualOnly ? (
        // Collapsed: keep handles for every port, pinned to header centre.
        <>
          {g.inputs.map(input => (
            <Handle
              key={`in-${input.name}`}
              type="target"
              position={Position.Left}
              id={input.name}
              className={`bio-handle bio-handle-in ${input.connected ? 'connected' : ''}`}
              {...portProps('in', input, HEADER_PIN)}
            />
          ))}
          {g.outputs.map(output => (
            <Handle
              key={`out-${output.name}`}
              type="source"
              position={Position.Right}
              id={output.name}
              className={`bio-handle bio-handle-out ${output.connected ? 'connected' : ''}`}
              {...portProps('out', output, HEADER_PIN)}
            />
          ))}
          {/* A parameter's connection point is in the body, which is hidden
              while collapsed: a linked one keeps a header-pinned handle so its
              link stays anchored. */}
          {linkedParamPorts(g).map(port => (
            <Handle
              key={`pin-${port.name}`}
              type="target"
              position={Position.Left}
              id={port.name}
              className="bio-handle bio-handle-in connected"
              {...portProps('in', port, HEADER_PIN)}
            />
          ))}
        </>
      ) : null}
    </div>
  );
}

type ResultsPart = typeof import('./NodeResults');

/** The code that shows results. Every step shares it, and it stays once it is there. */
const resultsPartAtom = atom<ResultsPart | null>(null);
/** A cloud run of before a reload is not painted on the canvas, but its results are there. */
const hasRunAtom = atom(get => get(canvasRunAtom) !== null || Object.keys(get(cloudNodeOutputsAtom)).length > 0);

/** Loaded when the workflow on screen has a run. */
function useResultsPart(): ResultsPart | null {
  const hasRun = useAtomValue(hasRunAtom);
  const [part, setPart] = useAtom(resultsPartAtom);
  const wanted = hasRun && !part;
  useEffect(() => {
    if (wanted) void import('./NodeResults').then(setPart, notifyCodeLoadFailure);
  }, [wanted, setPart]);
  return part;
}

/** What the last run left on the step. */
function LoadedResults(props: { viewId: string; nodeId: string }) {
  const part = useResultsPart();
  return part && <part.default {...props} />;
}

function LoadedResultMenu(props: { nodeId: string; title: string }) {
  const part = useResultsPart();
  return part && <part.NodeResultMenu {...props} />;
}

/** The linked parameters that are not port rows already, with their types. */
function linkedParamPorts(g: GraphNode): { name: string; type: string }[] {
  const specs = { ...g.meta?.input_types?.required, ...g.meta?.input_types?.optional };
  return g.linkedParams
    .filter(key => !g.inputs.some(port => port.name === key))
    .map(key => ({ name: key, type: specs[key]?.type || '' }));
}

// Content-compare port lists: a node the reconcile rebuilds (its own edit, or
// a canvas setting) gets fresh array + object identities, so a reference check
// (a === b) would re-render it even when nothing it paints changed. Compare by
// the fields that actually paint a port instead.
function portsEqual(a: Port[], b: Port[]): boolean {
  if (a === b) return true;
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i += 1) {
    if (a[i].name !== b[i].name || a[i].type !== b[i].type || a[i].connected !== b[i].connected) return false;
  }
  return true;
}

// Shallow-compare param maps (widget values). New object identity each reconcile,
// so compare keys + values by reference (values are primitives or stable refs).
function paramsEqual(a: Record<string, unknown>, b: Record<string, unknown>): boolean {
  if (a === b) return true;
  const ka = Object.keys(a);
  const kb = Object.keys(b);
  if (ka.length !== kb.length) return false;
  for (const k of ka) {
    if (a[k] !== b[k]) return false;
  }
  return true;
}

// React Flow supplies a fresh `data` object every render (incl. every drag
// frame, where only x/y changed). Compare only the fields that affect what this
// node paints — never position (React Flow moves the wrapper via CSS transform).
function bioNodePropsEqual(prev: NodeProps, next: NodeProps): boolean {
  if (prev.selected !== next.selected || prev.dragging !== next.dragging) return false;
  const a = prev.data as BioNodeData;
  const b = next.data as BioNodeData;
  if (a === b) return true;
  if (a.categoryLabel !== b.categoryLabel || a.missingDependency !== b.missingDependency) return false;
  const ga = a.g;
  const gb = b.g;
  if (ga === gb) return true;
  return (
    ga.width === gb.width &&
    ga.height === gb.height &&
    ga.color === gb.color &&
    ga.title === gb.title &&
    ga.collapsed === gb.collapsed &&
    ga.muted === gb.muted &&
    ga.bypassed === gb.bypassed &&
    ga.pinned === gb.pinned &&
    ga.shape === gb.shape &&
    ga.visualOnly === gb.visualOnly &&
    ga.isSubgraph === gb.isSubgraph &&
    ga.meta === gb.meta &&
    portsEqual(ga.inputs, gb.inputs) &&
    portsEqual(ga.outputs, gb.outputs) &&
    portsEqual(ga.headerInputs ?? [], gb.headerInputs ?? []) &&
    portsEqual(ga.headerOutputs ?? [], gb.headerOutputs ?? []) &&
    stringListEqual(ga.linkedParams, gb.linkedParams) &&
    paramsEqual(ga.params, gb.params) &&
    ga.paramsExpanded === gb.paramsExpanded &&
    sameParamLayers(ga.paramLayers, gb.paramLayers)
  );
}

// Content-compare the linked parameter key list (fresh array each reconcile).
function stringListEqual(a: readonly string[], b: readonly string[]): boolean {
  if (a === b) return true;
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i += 1) if (a[i] !== b[i]) return false;
  return true;
}

const BioNode = memo(BioNodeComponent, bioNodePropsEqual);
export default BioNode;
