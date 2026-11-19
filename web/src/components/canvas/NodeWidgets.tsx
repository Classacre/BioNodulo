// The parameter controls on a node's body, one ParamControl per interactive
// parameter, rendered INSIDE the custom node the native React Flow way. Edits
// are written straight back to the node's params via the BioNodeActions
// context. The node auto-sizes to fit these (React Flow measures the DOM), so
// there's no height math here.
//
// Every parameter that a link can set has a connection point at the start of
// its row, shown while the node is hovered, while a link is being drawn or
// once a link is attached. A parameter fed by a link shows its label and
// "linked" instead of a field: the run uses the link's value, so an edit there
// would be ignored. The stored value is kept and comes back with the field
// when the link is removed.
import '../../styles/ux/ports.css';
import { memo, useContext, type CSSProperties } from 'react';
import { Handle, Position } from '@xyflow/react';
import { useTranslation } from 'react-i18next';
import type { NodeMetadata } from '../../types';
import { getInteractiveWidgetEntries, isInteractiveWidgetSpec } from '../../utils/nodeLayout';
import { typeColor } from '../../utils/typeColors';
import { BioNodeActionsContext } from './bioNodeActions';
import ParamControl from './ParamControl';

// A parameter's connection point: a native target <Handle> whose id is the
// parameter key, so an edge into it sets the parameter.
function WidgetHandle({ pKey, type, linked }: { pKey: string; type: string; linked: boolean }) {
  return (
    <Handle
      type="target"
      position={Position.Left}
      id={pKey}
      className={`bio-handle bio-handle-in bio-widget-handle${linked ? ' connected' : ''}`}
      style={{ '--port-color': typeColor(type) } as CSSProperties}
      data-port={`in:${pKey}`}
      data-type={type}
    />
  );
}

function NodeWidgetsComponent({ nodeId, meta, params, linked }: {
  nodeId: string;
  meta: NodeMetadata | null;
  params: Record<string, unknown>;
  /** Parameter keys fed by a link. */
  linked: readonly string[];
}) {
  const { t } = useTranslation();
  const actions = useContext(BioNodeActionsContext);
  const entries = getInteractiveWidgetEntries(meta, params);
  if (entries.length === 0 || !actions) return null;
  return (
    <div className="bio-node-widgets">
      {entries.map(({ key, spec }) => {
        const isLinked = linked.includes(key);
        const label = spec.label || key;
        return (
          <div className={`bio-widget-wrap${isLinked ? ' is-linked' : ''}`} key={key} data-widget={key}>
            {isInteractiveWidgetSpec(spec) && <WidgetHandle pKey={key} type={spec.type || ''} linked={isLinked} />}
            {isLinked ? (
              <div className="bio-widget bio-widget-linked">
                <span className="bio-widget-label">{label}</span>
                <span className="bio-linked-pill">{t('canvas.connection.linked')}</span>
              </div>
            ) : (
              <ParamControl variant="node" pKey={key} spec={spec} value={params[key]}
                optional={Object.prototype.hasOwnProperty.call(meta?.input_types?.optional || {}, key)}
                onCommit={value => actions.setParam(nodeId, key, value, true)} />
            )}
          </div>
        );
      })}
    </div>
  );
}

const NodeWidgets = memo(NodeWidgetsComponent);
export default NodeWidgets;
