// The nodes of a template get fresh ids when it is opened. Everything that
// names a node follows them: links, named outputs, and the frame a node
// belongs to.
import type { Workflow } from '../../types';

export function remapTemplateWorkflow(data: Workflow): Workflow {
  const oldToNew = new Map<string, string>();
  const renamed = data.nodes.map((n, i) => {
    const newId = `${n.type}_${Date.now()}_${i}`;
    oldToNew.set(n.id, newId);
    return { ...n, id: newId };
  });
  // A frame can be listed after its members, so parents are renamed once every id is known.
  data.nodes = renamed.map(n => (n.parentId && oldToNew.has(n.parentId) ? { ...n, parentId: oldToNew.get(n.parentId) } : n));
  data.edges = data.edges.map(e => ({
    ...e,
    from: { ...e.from, node: oldToNew.get(e.from.node) || e.from.node },
    to: { ...e.to, node: oldToNew.get(e.to.node) || e.to.node },
  }));
  data.outputs = Object.fromEntries(
    Object.entries(data.outputs || {}).map(([name, nodeId]) => [
      name,
      oldToNew.get(nodeId) || nodeId,
    ]),
  );
  return data;
}
