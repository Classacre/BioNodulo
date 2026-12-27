// The mark on a node's header while something on it would stop a run: an
// input nothing fills, on the node or, for a subgraph node, inside it. A value
// that will most likely fail there, without being sure to, gets the quieter
// mark of a warning, and so do a link that brings another kind of data than
// its input takes and a step that was withdrawn, with the reason.
// Its name says what to do, on a subgraph node with the title of the node
// inside; the Issues panel lists the same.

import '../../styles/ux/issues.css';
import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import Icon from '../../components/ui/Icon';
import { issueViewId, useNodeIssues } from './issuesStore';

/** The inputs of a node (by its canvas id) that need a link, or another one than they have. */
export function useNodeIssueInputs(viewId: string): ReadonlySet<string> {
  const issues = useNodeIssues(viewId);
  return useMemo(() => new Set(issues
    .filter(issue => issue.kind === 'connection' && issue.input && [...issue.path ?? [], issue.nodeId].join('.') === viewId)
    .map(issue => issue.input as string)), [issues, viewId]);
}

export default function NodeIssueMark({ nodeId }: { nodeId: string }) {
  const { t } = useTranslation();
  const issues = useNodeIssues(nodeId);
  const blockers = issues.filter(issue => issue.severity === 'blocker');
  // A failed run is a warning too, but the node shows that itself.
  const shown = blockers.length > 0 ? blockers : issues.filter(issue => issue.kind === 'connection' || issue.kind === 'value' || issue.kind === 'withdrawn');
  if (shown.length === 0) return null;
  const { severity } = shown[0];
  // Of steps withdrawn for one reason, which stand together, the last gives it.
  const label = shown.map((issue, index) => [
    issueViewId(issue) !== nodeId && issue.title && `${issue.title}:`,
    t(issue.message.key, issue.message.values),
    issue.kind === 'withdrawn' && issue.detail !== shown[index + 1]?.detail && issue.detail,
  ].filter(Boolean).join(' ')).join('; ').replace(/\.; /g, '. ');
  return (
    <span className="bio-node-issue-mark" data-severity={severity} role="img" aria-label={label} title={label}>
      <Icon name={severity === 'blocker' ? 'warning' : 'info'} size={11} />
    </span>
  );
}
