import { useCallback, useState } from 'react';
import type { HostStatus, ResolveReport, Workflow } from '../../types';
import HostPrerequisitesBanner from './HostPrerequisitesBanner';
import MissingDependenciesBanner from './MissingDependenciesBanner';

/** Which banner content the user dismissed, by content key, across reloads. */
export const BANNER_DISMISSED_KEY = 'bionodulo.banner.dismissed.v1';

type BannerKind = 'host' | 'deps';
type DismissedBanners = Partial<Record<BannerKind, string>>;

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

function readDismissed(): DismissedBanners {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(BANNER_DISMISSED_KEY) ?? '{}');
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
    const out: DismissedBanners = {};
    for (const kind of ['host', 'deps'] as const) {
      const value = (parsed as Record<string, unknown>)[kind];
      if (typeof value === 'string') out[kind] = value;
    }
    return out;
  } catch {
    return {};
  }
}

function writeDismissed(next: DismissedBanners): void {
  try {
    localStorage.setItem(BANNER_DISMISSED_KEY, JSON.stringify(next));
  } catch {
    /* storage unavailable: the dismissal lasts for this session only */
  }
}

interface BannerStackProps {
  /** Host status to report, or null when the host banner does not apply. */
  hostStatus: HostStatus | null;
  /** Dependency report to report, or null when the dependency banner does not apply. */
  resolveReport: ResolveReport | null;
  workflow: Workflow;
  onOpenConsole: () => void;
  onRecheckHost: () => void;
  onResolve: () => void;
}

/**
 * The one slot for canvas banners: a column at the top of the visible canvas,
 * between the docked side panels, so two banners never share pixels and none
 * covers a panel. A dismissed banner stays hidden until what it reports
 * changes.
 */
export default function BannerStack({
  hostStatus, resolveReport, workflow, onOpenConsole, onRecheckHost, onResolve,
}: BannerStackProps) {
  const [dismissed, setDismissed] = useState<DismissedBanners>(readDismissed);
  const dismiss = useCallback((kind: BannerKind, key: string) => {
    setDismissed(prev => {
      const next = { ...prev, [kind]: key };
      writeDismissed(next);
      return next;
    });
  }, []);

  const hostKey = hostStatus ? hostBannerKey(hostStatus) : null;
  const depsKey = resolveReport ? depsBannerKey(resolveReport) : null;
  const showHost = hostStatus && hostKey !== null && dismissed.host !== hostKey;
  const showDeps = resolveReport && depsKey !== null && dismissed.deps !== depsKey;
  if (!showHost && !showDeps) return null;

  return (
    <div className="banner-stack">
      {showHost && (
        <HostPrerequisitesBanner
          status={hostStatus}
          onDismiss={() => dismiss('host', hostKey)}
          onOpenConsole={onOpenConsole}
          onRecheck={onRecheckHost}
        />
      )}
      {showDeps && (
        <MissingDependenciesBanner
          report={resolveReport}
          workflow={workflow}
          onDismiss={() => dismiss('deps', depsKey)}
          onOpenConsole={onOpenConsole}
          onResolve={onResolve}
        />
      )}
    </div>
  );
}
