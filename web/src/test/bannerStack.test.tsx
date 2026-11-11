import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { HostStatus, ResolveReport, Workflow } from '../types';
import BannerStack, { BANNER_DISMISSED_KEY, depsBannerKey, hostBannerKey } from '../components/layout/BannerStack';

vi.mock('../hooks/workflow', () => ({
  useDependencyInstall: () => ({ install: vi.fn(), installing: false, status: null }),
  installProgressMessage: () => '',
}));

const workflow: Workflow = {
  id: 'flow', version: '2.0', app: 'BioNodulo', name: 'Flow', description: '',
  nodes: [{ id: 'n0', type: 'fastqc', position: [0, 0], params: {} }], edges: [], groups: [], outputs: {},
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

function flow(id: string, nodeCount = 1): Workflow {
  return {
    ...workflow,
    id,
    nodes: Array.from({ length: nodeCount }, (_, i) => ({ id: `n${i}`, type: 'fastqc', position: [0, 0] as [number, number], params: {} })),
  };
}

function stack(host: HostStatus | null, deps: ResolveReport | null, open: Workflow = workflow) {
  return (
    <BannerStack
      hostStatus={host}
      resolveReport={deps}
      workflow={open}
      onOpenConsole={() => undefined}
      onRecheckHost={() => undefined}
      onResolve={() => undefined}
    />
  );
}

function renderStack(host: HostStatus | null, deps: ResolveReport | null, open: Workflow = workflow) {
  return render(stack(host, deps, open));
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
    const view = renderStack(hostStatus(['pixi']), report(['fastqc']));
    for (const button of screen.getAllByRole('button', { name: 'Dismiss' })) fireEvent.click(button);
    expect(screen.queryByText(hostTitle)).not.toBeInTheDocument();
    expect(screen.queryByText(depsTitle)).not.toBeInTheDocument();

    view.rerender(stack(hostStatus(['pixi']), report(['fastqc'])));
    expect(screen.queryByText(hostTitle)).not.toBeInTheDocument();
    expect(screen.queryByText(depsTitle)).not.toBeInTheDocument();

    view.rerender(stack(hostStatus(['pixi', 'bwrap']), report(['fastqc', 'multiqc'])));
    expect(screen.getByText(hostTitle)).toBeInTheDocument();
    expect(screen.getByText(depsTitle)).toBeInTheDocument();

    for (const button of screen.getAllByRole('button', { name: 'Dismiss' })) fireEvent.click(button);
    view.rerender(stack(null, report(['fastqc', 'multiqc'], 'env-2')));
    expect(screen.getByText(depsTitle)).toBeInTheDocument();
  });

  it('keeps a dependency dismissal to the workflow it was made in', () => {
    const view = renderStack(null, report(['fastqc']), flow('a'));
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
    expect(screen.queryByText(depsTitle)).not.toBeInTheDocument();

    // Workflow b reports the same missing tool in the same environment.
    view.rerender(stack(null, report(['fastqc']), flow('b')));
    expect(screen.getByText(depsTitle)).toBeInTheDocument();

    view.rerender(stack(null, report(['fastqc']), flow('a')));
    expect(screen.queryByText(depsTitle)).not.toBeInTheDocument();
  });

  it('shows the dependency banner again when the problem clears and comes back', () => {
    const view = renderStack(null, report(['fastqc']), flow('a'));
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }));

    // Unknown is not cleared: while the next check runs, the dismissal holds.
    view.rerender(stack(null, null, flow('a')));
    view.rerender(stack(null, report(['fastqc']), flow('a')));
    expect(screen.queryByText(depsTitle)).not.toBeInTheDocument();

    view.rerender(stack(null, { ...report([]), has_issues: false }, flow('a')));
    expect(screen.queryByText(depsTitle)).not.toBeInTheDocument();
    view.rerender(stack(null, report(['fastqc']), flow('a')));
    expect(screen.getByText(depsTitle)).toBeInTheDocument();

    // Removing every node clears it too.
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
    view.rerender(stack(null, null, flow('a', 0)));
    view.rerender(stack(null, report(['fastqc']), flow('a')));
    expect(screen.getByText(depsTitle)).toBeInTheDocument();
  });

  it('does not let a clean report left over from the previous tab clear another workflow', () => {
    const clean = { ...report([]), has_issues: false };
    const view = renderStack(null, report(['fastqc']), flow('b'));
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
    view.rerender(stack(null, clean, flow('a')));

    // Switching to b: for one render the report is still a's.
    view.rerender(stack(null, clean, flow('b')));
    view.rerender(stack(null, null, flow('b')));
    view.rerender(stack(null, report(['fastqc']), flow('b')));
    expect(screen.queryByText(depsTitle)).not.toBeInTheDocument();
  });

  it('keeps dependency dismissals out of storage and out of the next session', () => {
    const first = renderStack(null, report(['fastqc']));
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
    expect(screen.queryByText(depsTitle)).not.toBeInTheDocument();
    expect(localStorage.getItem(BANNER_DISMISSED_KEY)).toBeNull();
    first.unmount();

    renderStack(null, report(['fastqc']));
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
