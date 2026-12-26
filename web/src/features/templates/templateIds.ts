// The nodes of a template get fresh ids when it is opened, of the form every
// added node gets: it may replace what a tab held, whose last run must not show
// on them. What names a node follows by the one rule for ids (utils/stepIds.ts),
// named outputs too; the frames of groups an older template lists are made
// first, so they get fresh ids as well.
import type { Workflow } from '../../types';
import { withOwnIds } from '../../utils/stepIds';
import { framesFromLegacyGroups } from '../workflow/legacyGroups';

export function remapTemplateWorkflow(template: Workflow): Workflow {
  const data = framesFromLegacyGroups(template);
  const { nodes, edges, ids } = withOwnIds(data, new Set());
  return {
    ...data,
    nodes,
    edges,
    outputs: Object.fromEntries(Object.entries(data.outputs || {}).map(([name, nodeId]) => [name, ids.get(nodeId) ?? nodeId])),
  };
}
