import { useCallback, useState } from 'react';
import type { HostStatus, ResolveReport, Workflow } from '../../types';
import HostPrerequisitesBanner from './HostPrerequisitesBanner';
import MissingDependenciesBanner from './MissingDependenciesBanner';

/** Which host banner content the user dismissed, by content key, across reloads. */
export const BANNER_DISMISSED_KEY = 'bionodulo.banner.dismissed.v1';

function sortedNames(names: Iterable<string>): string {
  return Array.from(new Set(names)).sort().join(',');
}

/** Stable key of what the host banner reports: the missing tools. */
export function hostBannerKey(status: HostStatus): string {
  return `required:${sortedNames(status.missing_required ?? [])}|optional:${sortedNames(status.missing_optional ?? [])}`;
}

/** Stable key of what the dependency banner reports: the missing items and the environment. */
export function depsBannerKey(report: ResolveReport): string {
  return [
    `nodes:${sortedNames(report.missing_nodes.map(n => n.node_type))}`,
    `executables:${sortedNames(report.missing_executables.map(e => e.name))}`,
    `packages:${sortedNames(report.missing_packages.map(p => p.name))}`,
    `r:${sortedNames(report.missing_r_packages.map(p => p.name))}`,
    `env:${report.env_id ?? ''}`,
  ].join('|');
}

function readHostDismissed(): string | null {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(BANNER_DISMISSED_KEY) ?? '{}');
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return null;
    const value = (parsed as Record<string, unknown>).host;
    return typeof value === 'string' ? value : null;
  } catch {
    return null;
  }
}

function writeHostDismissed(key: string): void {
  try {
    localStorage.setItem(BANNER_DISMISSED_KEY, JSON.stringify({ host: key }));
  } catch {
    /* storage unavailable: the dismissal lasts for this session only */
  }
}

function withoutKey(map: Record<string, string>, key: string): Record<string, string> {
  if (!(key in map)) return map;
  const next = { ...map };
  delete next[key];
  return next;
}

interface BannerStackProps {
  /** Host status to report, or null when the host banner does not apply. */
  hostStatus: HostStatus | null;
  /**
   * The open workflow's latest dependency report, with or without issues, or
   * null when there is none or the dependency banner does not apply.
   */
  resolveReport: ResolveReport | null;
  workflow: Workflow;
  onOpenConsole: () => void;
  onRecheckHost: () => void;
  onResolve: () => void;
}

/**
 * The one slot for canvas banners: a column at the top of the visible canvas,
 * between the docked side panels, so two banners never share pixels and none
 * covers a panel. A dismissed host banner stays hidden, across reloads, until
 * the missing tools change. A dismissed dependency banner stays hidden only
 * for that workflow and that problem, and only until the page reloads: it
 * comes back in another workflow, when the problem changes, and when the
 * problem clears and returns.
 */
export default function BannerStack({
  hostStatus, resolveReport, workflow, onOpenConsole, onRecheckHost, onResolve,
}: BannerStackProps) {
  const [hostDismissed, setHostDismissed] = useState<string | null>(readHostDismissed);
  const dismissHost = useCallback((key: string) => {
    setHostDismissed(key);
    writeHostDismissed(key);
  }, []);

  // Dependency dismissals: workflow id -> the content key that was dismissed.
  const [depsDismissed, setDepsDismissed] = useState<Record<string, string>>({});
  const workflowKey = workflow.id ?? '';
  // A new report without issues, or a workflow with no nodes left, means the
  // problem is gone for this workflow, so its next occurrence shows again. Only
  // a new report counts: right after a tab switch the previous tab's report is
  // still here for one render.
  const [seenReport, setSeenReport] = useState(resolveReport);
  if (resolveReport !== seenReport) {
    setSeenReport(resolveReport);
    if (resolveReport && !resolveReport.has_issues) setDepsDismissed(prev => withoutKey(prev, workflowKey));
  }
  if (workflow.nodes.length === 0 && workflowKey in depsDismissed) {
    setDepsDismissed(prev => withoutKey(prev, workflowKey));
  }

  const hostKey = hostStatus ? hostBannerKey(hostStatus) : null;
  const depsReport = resolveReport?.has_issues ? resolveReport : null;
  const depsKey = depsReport ? depsBannerKey(depsReport) : null;
  const showHost = hostStatus && hostKey !== null && hostDismissed !== hostKey;
  const showDeps = depsReport && depsKey !== null && depsDismissed[workflowKey] !== depsKey;
  if (!showHost && !showDeps) return null;

  return (
    <div className="banner-stack">
      {showHost && (
        <HostPrerequisitesBanner
          status={hostStatus}
          onDismiss={() => dismissHost(hostKey)}
          onOpenConsole={onOpenConsole}
          onRecheck={onRecheckHost}
        />
      )}
      {showDeps && (
        <MissingDependenciesBanner
          report={depsReport}
          workflow={workflow}
          onDismiss={() => setDepsDismissed(prev => ({ ...prev, [workflowKey]: depsKey }))}
          onOpenConsole={onOpenConsole}
          onResolve={onResolve}
        />
      )}
    </div>
  );
}
