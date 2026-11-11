import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { HostStatus, ResolveReport, Workflow } from '../types';
import BannerStack, { BANNER_DISMISSED_KEY, depsBannerKey, hostBannerKey } from '../components/layout/BannerStack';

vi.mock('../hooks/workflow', () => ({
  useDependencyInstall: () => ({ install: vi.fn(), installing: false, status: null }),
  installProgressMessage: () => '',
}));

const workflow: Workflow = {
  version: '2.0', app: 'BioNodulo', name: 'Flow', description: '', nodes: [], edges: [], groups: [], outputs: {},
};

function hostStatus(missing: string[]): HostStatus {
  return {
    ready: false,
    checks: Object.fromEntries(missing.map(name => [name, { available: false, required: true, description: name }])) as HostStatus['checks'],
    missing_required: missing,
    missing_optional: [],
    message: '',
  };
}

function report(executables: string[], envId = 'env-1'): ResolveReport {
  return {
    missing_nodes: [],
    missing_executables: executables.map(name => ({ name, conda_package: name, node_types: [], message: '' })),
    missing_packages: [],
    missing_r_packages: [],
    required_packages: [],
    env_id: envId,
    env_ready: false,
    installable: true,
    errors: [],
    has_issues: true,
    summary: `${executables.length} missing`,
  };
}

function renderStack(host: HostStatus | null, deps: ResolveReport | null) {
  return render(
    <BannerStack
      hostStatus={host}
      resolveReport={deps}
      workflow={workflow}
      onOpenConsole={() => undefined}
      onRecheckHost={() => undefined}
      onResolve={() => undefined}
    />,
  );
}

const hostTitle = 'Host prerequisite missing:';
const depsTitle = 'Missing dependencies:';

describe('BannerStack', () => {
  beforeEach(async () => {
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    localStorage.clear();
  });

  afterEach(() => localStorage.clear());

  it('stacks both banners as separate rows of one slot', () => {
    const { container } = renderStack(hostStatus(['pixi']), report(['fastqc']));

    const slots = container.querySelectorAll('.banner-stack');
    expect(slots).toHaveLength(1);
    const banners = Array.from(slots[0].children);
    expect(banners).toHaveLength(2);
    expect(within(banners[0] as HTMLElement).getByText(hostTitle)).toBeInTheDocument();
    expect(within(banners[1] as HTMLElement).getByText(depsTitle)).toBeInTheDocument();
    for (const banner of banners) expect((banner as HTMLElement).style.position).toBe('');
  });

  it('renders nothing when no banner applies', () => {
    const { container } = renderStack(null, null);
    expect(container.querySelector('.banner-stack')).toBeNull();
  });

  it('keeps a dismissed banner dismissed after a remount with the same content', () => {
    const first = renderStack(hostStatus(['pixi', 'bwrap']), report(['fastqc']));
    const hostBanner = screen.getByText(hostTitle).closest('.dep-banner') as HTMLElement;
    fireEvent.click(within(hostBanner).getByRole('button', { name: 'Dismiss' }));
    expect(screen.queryByText(hostTitle)).not.toBeInTheDocument();
    first.unmount();

    // Same missing tools in another order: same content.
    renderStack(hostStatus(['bwrap', 'pixi']), report(['fastqc']));

    expect(screen.queryByText(hostTitle)).not.toBeInTheDocument();
    expect(screen.getByText(depsTitle)).toBeInTheDocument();
  });

  it('brings a dismissed banner back when what it reports changes', () => {
    const first = renderStack(null, report(['fastqc']));
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
    first.unmount();

    const again = renderStack(null, report(['fastqc']));
    expect(screen.queryByText(depsTitle)).not.toBeInTheDocument();
    again.unmount();

    const other = renderStack(null, report(['fastqc', 'multiqc']));
    expect(screen.getByText(depsTitle)).toBeInTheDocument();
    other.unmount();

    renderStack(null, report(['fastqc'], 'env-2'));
    expect(screen.getByText(depsTitle)).toBeInTheDocument();
  });

  it('stores dismissals by content key and ignores an unreadable store', () => {
    localStorage.setItem(BANNER_DISMISSED_KEY, 'not json');
    renderStack(hostStatus(['pixi']), null);
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }));

    expect(JSON.parse(localStorage.getItem(BANNER_DISMISSED_KEY) ?? '{}')).toEqual({
      host: hostBannerKey(hostStatus(['pixi'])),
    });
    expect(depsBannerKey(report(['b', 'a']))).toBe(depsBannerKey(report(['a', 'b'])));
  });
});
