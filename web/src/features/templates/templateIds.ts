// The nodes of a template get fresh ids when it is opened, of the form every
// added node gets (newNodeId). Everything that names a node follows them:
// links, named outputs, and the frame a node belongs to. (The workflow's
// legacy groups name no node.)
import type { Workflow } from '../../types';
import { newNodeId } from '../canvasInput/createNode';

export function remapTemplateWorkflow(data: Workflow): Workflow {
  const oldToNew = new Map(data.nodes.map(node => [node.id, newNodeId(node.type)]));
  const renamed = (id: string) => oldToNew.get(id) || id;
  return {
    ...data,
    // A frame can be listed after its members, so parents are renamed from the full map.
    nodes: data.nodes.map(node => ({
      ...node,
      id: renamed(node.id),
      ...(node.parentId ? { parentId: renamed(node.parentId) } : {}),
    })),
    edges: data.edges.map(edge => ({
      ...edge,
      from: { ...edge.from, node: renamed(edge.from.node) },
      to: { ...edge.to, node: renamed(edge.to.node) },
    })),
    outputs: Object.fromEntries(Object.entries(data.outputs || {}).map(([name, nodeId]) => [name, renamed(nodeId)])),
  };
}
