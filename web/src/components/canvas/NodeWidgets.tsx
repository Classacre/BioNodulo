// The parameter controls on a node's body, one ParamControl per interactive
// parameter, rendered INSIDE the custom node the native React Flow way. Edits
// are written straight back to the node's params via the BioNodeActions
// context. The node auto-sizes to fit these (React Flow measures the DOM), so
// there's no height math here.
import { memo, useContext } from 'react';
import { Handle, Position, useNodeConnections } from '@xyflow/react';
import type { NodeMetadata } from '../../types';
import { getInteractiveWidgetEntries } from '../../utils/nodeLayout';
import { BioNodeActionsContext } from './bioNodeActions';
import ParamControl from './ParamControl';

// Input dot beside a promoted widget: a native target <Handle> (id = param key)
// so an edge can drive the widget's value. The widget itself stays rendered —
// this only exposes a connection point. Fills in when an edge is attached.
function WidgetHandle({ pKey }: { pKey: string }) {
  const connections = useNodeConnections({ handleType: 'target', handleId: pKey });
  return (
    <Handle
      type="target"
      position={Position.Left}
      id={pKey}
      className={`bio-handle bio-handle-in bio-widget-handle ${connections.length ? 'connected' : ''}`}
    />
  );
}

function NodeWidgetsComponent({ nodeId, meta, params, promoted }: {
  nodeId: string;
  meta: NodeMetadata | null;
  params: Record<string, unknown>;
  // Param keys promoted to input ports — rendered as handles, not widgets.
  promoted?: readonly string[];
}) {
  const actions = useContext(BioNodeActionsContext);
  const entries = getInteractiveWidgetEntries(meta, params);
  if (entries.length === 0 || !actions) return null;
  const promotedSet = promoted && promoted.length ? new Set(promoted) : null;
  return (
    <div className="bio-node-widgets">
      {entries.map(({ key, spec }) => {
        const isPromoted = promotedSet?.has(key) ?? false;
        return (
          <div className={`bio-widget-wrap ${isPromoted ? 'has-input' : ''}`} key={key}>
            {isPromoted && <WidgetHandle pKey={key} />}
            <ParamControl variant="node" pKey={key} spec={spec} value={params[key]}
              optional={Object.prototype.hasOwnProperty.call(meta?.input_types?.optional || {}, key)}
              onCommit={value => actions.setParam(nodeId, key, value, true)} />
          </div>
        );
      })}
    </div>
  );
}

const NodeWidgets = memo(NodeWidgetsComponent);
export default NodeWidgets;
