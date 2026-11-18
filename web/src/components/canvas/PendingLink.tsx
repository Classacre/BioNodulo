// The link the user let go of in empty canvas, kept on screen as a dashed line
// from its port to the point where Quick Add will put the node, for as long as
// the search is open. Drawn in flow coordinates, so it sits in the graph.
import '../../styles/ux/quick-add.css';
import { getBezierPath, Position, useInternalNode, ViewportPortal } from '@xyflow/react';
import { useAtomValue } from 'jotai';
import { quickAddAtom } from '../../features/canvasInput/quickAdd';
import { edgeColorForSource } from '../../utils';

export default function PendingLink() {
  const request = useAtomValue(quickAddAtom);
  const pending = request?.pending;
  const node = useInternalNode(pending?.nodeId ?? '');
  if (!request || !pending || !node) return null;
  const fromOutput = pending.handleType === 'source';
  const handles = fromOutput ? node.internals.handleBounds?.source : node.internals.handleBounds?.target;
  const handle = handles?.find(candidate => candidate.id === pending.handleId);
  if (!handle) return null;
  const { x, y } = node.internals.positionAbsolute;
  const port = { x: x + handle.x + handle.width / 2, y: y + handle.y + handle.height / 2 };
  const [path] = getBezierPath({
    sourceX: fromOutput ? port.x : request.flow.x,
    sourceY: fromOutput ? port.y : request.flow.y,
    sourcePosition: Position.Right,
    targetX: fromOutput ? request.flow.x : port.x,
    targetY: fromOutput ? request.flow.y : port.y,
    targetPosition: Position.Left,
  });
  return (
    <ViewportPortal>
      <svg className="quick-add-pending-link" aria-hidden="true">
        <path d={path} style={{ stroke: edgeColorForSource(pending.dataType) }} />
      </svg>
    </ViewportPortal>
  );
}
