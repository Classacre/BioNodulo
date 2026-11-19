// Native React Flow group node (sub-flow container). Uses the built-in `group`
// node type semantics — no handles; child nodes reference it via parentId and
// move with it. Adds a resizer and a title label inside the frame's top-left
// corner, renamed in place. What can be done with a selected frame is in the
// canvas's selection toolbar. The tinted body sits behind its children (React
// Flow renders parents under their children).
import '../../styles/ux/selection.css';
import { memo, useContext } from 'react';
import { NodeResizer, type NodeProps } from '@xyflow/react';
import { BioNodeActionsContext } from './bioNodeActions';
import InlineTitle from './InlineTitle';

interface GroupNodeData extends Record<string, unknown> {
  title: string;
  color: string;
}

function GroupNodeComponent({ id, data, selected }: NodeProps) {
  const actions = useContext(BioNodeActionsContext);
  const { title, color } = data as GroupNodeData;

  return (
    <div
      className={`bio-group-node ${selected ? 'selected' : ''}`}
      style={{ ['--bio-group-color' as string]: color }}
    >
      <NodeResizer
        isVisible={selected}
        minWidth={140}
        minHeight={90}
        onResizeEnd={(_e, params) => actions?.resize(id, Math.round(params.width), Math.round(params.height))}
      />
      <InlineTitle nodeId={id} title={title} className="bio-group-node-label" onCommit={next => actions?.setTitle(id, next)} />
    </div>
  );
}

const GroupNode = memo(GroupNodeComponent);
export default GroupNode;
