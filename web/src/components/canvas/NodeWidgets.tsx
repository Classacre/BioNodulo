// The parameter controls on a node's body, one ParamControl per parameter it
// shows, rendered INSIDE the custom node the native React Flow way. Edits are
// written straight back to the node's params via the BioNodeActions context.
// The node auto-sizes to fit these (React Flow measures the DOM), so there's
// no height math here.
//
// A node shows its parameters in layers (utils/paramVisibility): the required
// ones and the ones set or linked, then a row "N more" that opens the rest in
// place, and inside that "Advanced". How far a node is opened is kept on the
// node (ui.paramsExpanded). The label column is as wide as the longest label
// of the node, hidden rows included (held in place with no height), so
// opening or closing a layer moves no column. While a field of the node has
// the focus, no row
// changes layer, so a value set back to its default does not take its row
// away from under the user; the layers settle when the focus leaves the node.
// Tab and Shift+Tab go round the fields of the node in the order they are
// drawn; a field they reach out of sight is brought into sight
// (hooks/useFieldFocusGuard).
//
// Every parameter that a link can set has a connection point at the start of
// its row, shown while the node is hovered, while a link is being drawn or
// once a link is attached. A parameter fed by a link is always shown, with its
// label and "linked" instead of a field: the run uses the link's value, so an
// edit there would be ignored. The stored value is kept and comes back with
// the field when the link is removed. Zoomed out (ZoomLod) only the linked
// parameters keep their connection point.
import '../../styles/ux/ports.css';
import '../../styles/ux/node-body.css';
import {
  memo, useContext, useEffect, useRef, useState, type CSSProperties, type FocusEvent, type KeyboardEvent,
} from 'react';
import { Handle, Position, useUpdateNodeInternals } from '@xyflow/react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import type { InputSpec, NodeMetadata } from '../../types';
import { gathersLinks } from '../../utils/inputLinks';
import { takesFreeText } from '../../utils/nodeInputVisibility';
import { isInteractiveWidgetSpec, type WidgetEntry } from '../../utils/nodeLayout';
import { paramLabel } from '../../utils/paramLabels';
import { drawnParams, type ParamLayers, type ParamsExpanded } from '../../utils/paramVisibility';
import { portColorVars } from '../../utils/typeColors';
import Icon from '../ui/Icon';
import { BioNodeActionsContext } from './bioNodeActions';
import ParamControl from './ParamControl';
import { labelOnOwnRow, moveFieldFocus } from './paramField';
import { canvasLowDetailAtom } from './ZoomLod';

type Layer = keyof ParamLayers;
const LAYERS: readonly Layer[] = ['shown', 'more', 'advanced'];

// A parameter's connection point: a native target <Handle> whose id is the
// parameter key, so an edge into it sets the parameter.
function WidgetHandle({ pKey, spec, linked }: { pKey: string; spec: InputSpec; linked: boolean }) {
  const type = spec.type || '';
  return (
    <Handle
      type="target"
      position={Position.Left}
      id={pKey}
      className={`bio-handle bio-handle-in bio-widget-handle${linked ? ' connected' : ''}`}
      style={portColorVars(type) as CSSProperties}
      data-port={`in:${pKey}`}
      data-type={type}
      data-gathers={gathersLinks(spec) ? '' : undefined}
    />
  );
}

/** The layer each parameter is in. */
function layerOf(layers: ParamLayers): Map<string, Layer> {
  const map = new Map<string, Layer>();
  for (const layer of LAYERS) for (const { key } of layers[layer]) map.set(key, layer);
  return map;
}

/**
 * The layers as drawn: while `held` (the layers when the focus came into the
 * node), a parameter stays in the layer it was in; a linked one is always
 * shown. Each layer keeps the catalogue's order.
 */
function heldLayers(
  layers: ParamLayers, held: Map<string, Layer> | null, linked: readonly string[], meta: NodeMetadata | null,
): ParamLayers {
  if (!held) return layers;
  const result: ParamLayers = { shown: [], more: [], advanced: [] };
  let moved = false;
  for (const layer of LAYERS) {
    for (const entry of layers[layer]) {
      const target = linked.includes(entry.key) ? 'shown' : held.get(entry.key) ?? layer;
      moved ||= target !== layer;
      result[target].push(entry);
    }
  }
  if (!moved) return layers;
  // A row held in a layer it no longer belongs to takes its catalogue place there.
  const keys = Object.keys({ ...meta?.input_types?.required, ...meta?.input_types?.optional });
  const order = new Map(keys.map((key, index) => [key, index]));
  const byOrder = (a: WidgetEntry, b: WidgetEntry) => (order.get(a.key) ?? 0) - (order.get(b.key) ?? 0);
  for (const layer of LAYERS) result[layer].sort(byOrder);
  return result;
}

function NodeWidgetsComponent({ nodeId, meta, params, linked, layers, expanded }: {
  nodeId: string;
  meta: NodeMetadata | null;
  params: Record<string, unknown>;
  /** Parameter keys fed by a link. */
  linked: readonly string[];
  layers: ParamLayers;
  /** How far the hidden parameters are opened (ui.paramsExpanded). */
  expanded: ParamsExpanded | undefined;
}) {
  const { t } = useTranslation();
  const actions = useContext(BioNodeActionsContext);
  const low = useAtomValue(canvasLowDetailAtom);
  // The layers as they were when the focus came in. Opening or closing the
  // node lays it out afresh: a parameter set while it was open is shown
  // once it is closed, and stays there when it is opened again.
  const [held, setHeld] = useState<{ expanded: ParamsExpanded | undefined; layers: Map<string, Layer> } | null>(null);
  const holding = held && held.expanded === expanded ? held.layers : null;
  const drawn = heldLayers(layers, holding, linked, meta);
  const moreOpen = expanded !== undefined;
  // Without "more" parameters the Advanced row is the only one, and opens with it.
  const advancedOpen = drawn.more.length === 0 ? moreOpen : expanded === 'all';
  const drawnKeys = drawnParams(drawn, expanded).map(entry => entry.key).join('\n');

  // Rows that come, go or change places without the node changing size move
  // connection points React Flow would not measure again by itself.
  const updateNodeInternals = useUpdateNodeInternals();
  const measuredKeys = useRef(drawnKeys);
  useEffect(() => {
    if (measuredKeys.current === drawnKeys) return;
    measuredKeys.current = drawnKeys;
    updateNodeInternals(nodeId);
  }, [drawnKeys, nodeId, updateNodeInternals]);

  if (!actions || (drawn.shown.length + drawn.more.length + drawn.advanced.length) === 0) return null;

  const row = ({ key, spec }: WidgetEntry) => {
    const isLinked = linked.includes(key);
    return (
      <div className={`bio-widget-wrap${isLinked ? ' is-linked' : ''}`} key={key} data-widget={key}>
        {isInteractiveWidgetSpec(spec) && (!low || isLinked) && <WidgetHandle pKey={key} spec={spec} linked={isLinked} />}
        {isLinked ? (
          <div className="bio-widget bio-widget-linked">
            <span className="bio-widget-label">{paramLabel(key, spec)}</span>
            <span className="bio-linked-pill">{t('canvas.connection.linked')}</span>
          </div>
        ) : (
          <ParamControl variant="node" pKey={key} spec={spec} value={params[key]}
            optional={Object.prototype.hasOwnProperty.call(meta?.input_types?.optional || {}, key)}
            freeText={takesFreeText(spec, meta, params)}
            onCommit={value => actions.setParam(nodeId, key, value, true)} />
        )}
      </div>
    );
  };
  const toggle = (id: Layer, open: boolean, text: string, next: ParamsExpanded | undefined) => (
    <div className="bio-params-toggle-row" key={`toggle-${id}`}>
      <button type="button" className="bio-params-toggle nodrag nopan" aria-expanded={open}
        onClick={() => { setHeld(null); actions.setParamsExpanded(nodeId, next); }}>
        <Icon name={open ? 'chevronDown' : 'chevronRight'} size={12} />
        <span>{text}</span>
      </button>
    </div>
  );
  const hiddenCount = drawn.more.length + drawn.advanced.length;
  const hidden = [...(moreOpen ? [] : drawn.more), ...(advancedOpen ? [] : drawn.advanced)]
    .filter(({ key, spec }) => !labelOnOwnRow(key, spec));
  const advancedNext = drawn.more.length === 0 ? (advancedOpen ? undefined : 'all') : (advancedOpen ? 'more' : 'all');

  const onFocus = () => {
    if (!holding) setHeld({ expanded, layers: layerOf(drawn) });
  };
  const onBlur = (event: FocusEvent<HTMLDivElement>) => {
    if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setHeld(null);
  };
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== 'Tab' || event.altKey || event.ctrlKey || event.metaKey) return;
    if (event.target instanceof Element && moveFieldFocus(event.target, event.shiftKey ? -1 : 1)) event.preventDefault();
  };

  return (
    <div className="bio-node-widgets" onFocus={onFocus} onBlur={onBlur} onKeyDown={onKeyDown}>
      {drawn.shown.map(row)}
      {drawn.more.length > 0 && toggle('more', moreOpen, t('canvas.params.more', { count: hiddenCount }), moreOpen ? undefined : 'more')}
      {moreOpen && drawn.more.map(row)}
      {drawn.advanced.length > 0 && (drawn.more.length === 0 || moreOpen)
        && toggle('advanced', advancedOpen, t('canvas.params.advanced', { count: drawn.advanced.length }), advancedNext)}
      {advancedOpen && drawn.advanced.map(row)}
      {hidden.map(({ key, spec }) => (
        <div className="bio-widget-sizer" key={`size-${key}`} aria-hidden="true">
          <span className="bio-widget-sizer-label">{paramLabel(key, spec)}</span>
        </div>
      ))}
    </div>
  );
}

const NodeWidgets = memo(NodeWidgetsComponent);
export default NodeWidgets;
