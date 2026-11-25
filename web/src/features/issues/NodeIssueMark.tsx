// The mark on a node's header while something on it would stop a run: an
// input nothing fills, on the node or, for a subgraph node, inside it. Its
// name says what to do; the Issues panel lists the same.

import '../../styles/ux/issues.css';
import { useMemo } from 'react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import Icon from '../../components/ui/Icon';
import { issuesForNodeAtomFamily } from './issuesStore';

/** The inputs of a node (by its canvas id) that need a link before the workflow can run. */
export function useNodeIssueInputs(viewId: string): ReadonlySet<string> {
  const issues = useAtomValue(issuesForNodeAtomFamily(viewId));
  return useMemo(() => new Set(issues
    .filter(issue => issue.kind === 'connection' && issue.input && [...issue.path ?? [], issue.nodeId].join('.') === viewId)
    .map(issue => issue.input as string)), [issues, viewId]);
}

export default function NodeIssueMark({ nodeId }: { nodeId: string }) {
  const { t } = useTranslation();
  const issues = useAtomValue(issuesForNodeAtomFamily(nodeId));
  const blockers = issues.filter(issue => issue.severity === 'blocker');
  if (blockers.length === 0) return null;
  const label = blockers.map(issue => t(issue.message.key, issue.message.values)).join('; ');
  return (
    <span className="bio-node-issue-mark" role="img" aria-label={label} title={label}>
      <Icon name="warning" size={11} />
    </span>
  );
}
