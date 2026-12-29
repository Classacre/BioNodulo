import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import type { Workflow } from '../types';
import '../i18n';
import en from '../i18n/locales/en';
import es from '../i18n/locales/es';

const apiMocks = vi.hoisted(() => ({
  apiGet: vi.fn(),
  apiPost: vi.fn(() => Promise.resolve({})),
}));

vi.mock('../api/client', () => apiMocks);

const workflow: Workflow = {
  version: '1.0',
  app: 'BioNodulo',
  name: 'Stats workflow',
  description: '',
  nodes: [
    {
      id: 'n1',
      type: 'input_file',
      position: [0, 0],
      params: {},
      node_info: { id: 'input_file', display_name: 'Input', category: 'Input' },
    } as Workflow['nodes'][number],
  ],
  edges: [],
};

import { notify, dismissNotification, dismissAllNotifications, getNotificationsSnapshot, toast, updateNotification } from '../state/notifications';
import { setSetting } from '../settings/store';
import DynamicIsland from '../components/layout/status-island/DynamicIsland';
import { EMPTY_DOI_TELEMETRY } from '../components/layout/status-island/DoiTelemetryPanel';

describe('DynamicIsland', () => {
  beforeEach(() => {
    apiMocks.apiGet.mockRejectedValue(new Error('no backend'));
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders the minimized pill with workflow shape and nothing else', () => {
    render(<DynamicIsland workflow={workflow} systemStats={false} />);
    const pill = screen.getByRole('button');
    expect(pill.className).toContain('island-pill');
    expect(pill.textContent).toBe('1 node');
    // No peek card, no full panel in the default state.
    expect(document.querySelector('.island-peek')).toBeNull();
    expect(document.querySelector('.island-full')).toBeNull();
  });

  it('renders nothing when the workflow is empty and there is nothing to show', () => {
    const empty = { ...workflow, nodes: [] };
    const { container } = render(<DynamicIsland workflow={empty} systemStats={false} />);
    expect(container.firstChild).toBeNull();
  });

  it('peeks (partial expand) when an AI build stage advances, and folds back after quiet', async () => {
    vi.useFakeTimers();
    try {
      const { rerender } = render(
        <DynamicIsland workflow={workflow} systemStats={false} doi={EMPTY_DOI_TELEMETRY} />,
      );
      expect(document.querySelector('.island-peek')).toBeNull();

      rerender(
        <DynamicIsland
          workflow={workflow}
          systemStats={false}
          doi={{ ...EMPTY_DOI_TELEMETRY, active: true, lines: ['Analyzing paper…'] }}
        />,
      );
      // The event-driven partial expansion — NOT the full panel.
      expect(document.querySelector('.island-peek')).not.toBeNull();
      expect(document.querySelector('.island-full')).toBeNull();
      expect(document.querySelector('.island-peek-line')?.textContent).toContain('Analyzing paper');

      // Quiet for longer than the peek window → back to the pill.
      act(() => { vi.advanceTimersByTime(6000); });
      expect(document.querySelector('.island-peek')).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it('marks the interrupted DOI stage as failed instead of claiming the paper was built', () => {
    const { rerender } = render(
      <DynamicIsland workflow={workflow} systemStats={false} doi={EMPTY_DOI_TELEMETRY} />,
    );
    rerender(<DynamicIsland workflow={workflow} systemStats={false} doi={{
      ...EMPTY_DOI_TELEMETRY, active: true, result: 'running', lines: ['Resolving DOI…', 'Analysing paper…'],
    }} />);
    rerender(<DynamicIsland workflow={workflow} systemStats={false} doi={{
      ...EMPTY_DOI_TELEMETRY, result: 'failed', lines: ['Resolving DOI…', 'Analysing paper…'],
    }} />);
    expect(document.querySelector('.island-peek-title')?.textContent).toBe('Paper import failed');
    fireEvent.click(document.querySelector('.island-pill') as HTMLElement);
    expect(document.querySelector('.workflow-stats-doi-title')?.textContent).toBe('Paper import failed');
    expect(Array.from(document.querySelectorAll('.workflow-stats-doi-mark')).map(mark => mark.textContent)).toEqual(['✓', '✕']);
    expect(document.querySelector('.island-full')?.textContent).not.toContain('Built from paper');
  });

  it('fully expands on click and folds on the collapse button', () => {
    render(<DynamicIsland workflow={workflow} systemStats={false} />);
    fireEvent.click(screen.getByRole('button'));
    expect(document.querySelector('.island-full')).not.toBeNull();
    // Shape stats row with the node/edge counts renders in the full panel.
    expect(document.querySelector('.workflow-stats-row')?.textContent).toContain('1');

    fireEvent.click(screen.getByRole('button', { name: /collapse/i }));
    expect(document.querySelector('.island-full')).toBeNull();
    expect(screen.getByRole('button').className).toContain('island-pill');
  });

  it('folds the full panel on Escape through the editor\'s Escape command, not while a dialog or a text field has the key', async () => {
    const { installTestCommands } = await import('./helpers/commands');
    const exitSubgraph = vi.fn();
    const commands = installTestCommands({ canvas: { exitSubgraph } as never });
    onTestFinished(commands.dispose);
    render(<><DynamicIsland workflow={workflow} systemStats={false} /><input aria-label="A field" /></>);
    fireEvent.click(screen.getByRole('button'));
    expect(document.querySelector('.island-full')).not.toBeNull();

    // A text field keeps its Escape.
    fireEvent.keyDown(screen.getByRole('textbox', { name: 'A field' }), { key: 'Escape' });
    expect(document.querySelector('.island-full')).not.toBeNull();
    // So does an open dialog: only the top layer answers.
    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay';
    document.body.appendChild(overlay);
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(document.querySelector('.island-full')).not.toBeNull();
    overlay.remove();

    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(document.querySelector('.island-full')).toBeNull();
    // The press folded the panel and did nothing else.
    expect(exitSubgraph).not.toHaveBeenCalled();
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(exitSubgraph).toHaveBeenCalledOnce();
  });

  it('asks the host for its load only while the setting to show it is on', async () => {
    apiMocks.apiGet.mockResolvedValue({
      system: { os: 'linux', cpu_count: 8, cpu_percent: 42, cpu_temp_c: null, ram_total: 16e9, ram_used: 8e9, ram_free: 8e9, ram_percent: 50 },
      devices: [],
    });
    render(<DynamicIsland workflow={workflow} />);
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 50)); });
    expect(apiMocks.apiGet).not.toHaveBeenCalledWith('/system_stats');
    expect(document.querySelector('.island-pill')?.textContent).toBe('1 node');

    act(() => setSetting('bionodulo.ui.showSystemStats', true));
    try {
      await waitFor(() => expect(document.querySelector('.island-pill')?.textContent).toBe('1 node · 42% CPU · 50% RAM'));
    } finally {
      act(() => setSetting('bionodulo.ui.showSystemStats', false));
    }
    await waitFor(() => expect(document.querySelector('.island-pill')?.textContent).toBe('1 node'));
  });

  it('shows the host load in the full panel only when the backend reports it', async () => {
    setSetting('bionodulo.ui.showSystemStats', true);
    onTestFinished(() => setSetting('bionodulo.ui.showSystemStats', false));
    // A host that answers /system_stats without the system block (a stub, an older backend).
    apiMocks.apiGet.mockResolvedValue({});
    const { unmount } = render(<DynamicIsland workflow={workflow} />);
    await waitFor(() => expect(apiMocks.apiGet).toHaveBeenCalledWith('/system_stats'));
    fireEvent.click(document.querySelector('.island-pill') as HTMLElement);
    expect(document.querySelector('.island-full')).not.toBeNull();
    expect(document.querySelector('.system-stats')).toBeNull();
    unmount();

    apiMocks.apiGet.mockResolvedValue({
      system: { os: 'linux', cpu_count: 8, cpu_percent: 42, cpu_temp_c: null, ram_total: 16e9, ram_used: 8e9, ram_free: 8e9, ram_percent: 50 },
      devices: [],
    });
    render(<DynamicIsland workflow={workflow} />);
    await waitFor(() => expect(document.querySelector('.island-pill')?.textContent).toContain('42%'));
    fireEvent.click(document.querySelector('.island-pill') as HTMLElement);
    expect(document.querySelector('.system-stats')?.textContent).toContain('42%');
  });

  it('keeps the user-pinned state: a click beats auto-peek/auto-fold', () => {
    vi.useFakeTimers();
    try {
      const { rerender } = render(
        <DynamicIsland workflow={workflow} systemStats={false} doi={EMPTY_DOI_TELEMETRY} />,
      );
      // User expands to the full panel…
      fireEvent.click(screen.getByRole('button'));
      // …then AI lines arrive. The island must NOT leave the full state.
      rerender(
        <DynamicIsland
          workflow={workflow}
          systemStats={false}
          doi={{ ...EMPTY_DOI_TELEMETRY, active: true, lines: ['stage 1'] }}
        />,
      );
      rerender(
        <DynamicIsland
          workflow={workflow}
          systemStats={false}
          doi={{ ...EMPTY_DOI_TELEMETRY, active: false, lines: ['stage 1'] }}
        />,
      );
      act(() => { vi.advanceTimersByTime(10000); });
      expect(document.querySelector('.island-full')).not.toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it('shows an unread badge and peeks for new notifications', async () => {
    render(<DynamicIsland workflow={workflow} systemStats={false} />);
    expect(document.querySelector('.island-badge')).toBeNull();

    act(() => {
      notify({ title: 'Run finished', tone: 'success' });
    });
    await waitFor(() => expect(document.querySelector('.island-badge')).not.toBeNull());
    // A new toast peeks the island with its title.
    await waitFor(() =>
      expect(document.querySelector('.island-peek-title')?.textContent).toContain('Run finished'),
    );

    // Full panel lists it and dismissing removes it.
    fireEvent.click(document.querySelector('.island-pill') as HTMLElement);
    expect(screen.getByText('Run finished')).toBeTruthy();
    const dismiss = screen.getByRole('button', { name: /dismiss/i });
    fireEvent.click(dismiss);
    await waitFor(() => expect(screen.queryByText('Run finished')).toBeNull());
  });

  it('opens the notification list, not the statistics, from the count beside the pill', () => {
    onTestFinished(() => dismissAllNotifications());
    render(<DynamicIsland workflow={workflow} systemStats={false} />);
    act(() => {
      notify({ title: 'Run finished', tone: 'success' });
      notify({ title: 'Saved', tone: 'info' });
    });

    fireEvent.click(screen.getByRole('button', { name: 'Show 2 notifications' }));
    expect(document.querySelector('.island-full')).not.toBeNull();
    expect(document.querySelector('.island-notifications')?.textContent).toContain('Run finished');
    expect(document.querySelector('.workflow-stats-row')).toBeNull();

    // The pill itself still opens everything.
    fireEvent.click(screen.getByRole('button', { name: /collapse/i }));
    fireEvent.click(document.querySelector('.island-pill') as HTMLElement);
    expect(document.querySelector('.workflow-stats-row')).not.toBeNull();
    expect(document.querySelector('.island-notifications')).not.toBeNull();
  });
});

describe('DynamicIsland toasts', () => {
  beforeEach(() => {
    apiMocks.apiGet.mockRejectedValue(new Error('no backend'));
    dismissAllNotifications();
  });
  afterEach(() => {
    dismissAllNotifications();
    vi.useRealTimers();
  });

  it('peeks the newest toast, not the oldest', () => {
    render(<DynamicIsland workflow={workflow} systemStats={false} />);
    act(() => {
      notify({ id: 'old', title: 'Old failure', tone: 'error', duration: 0 });
      notify({ id: 'new', title: 'Finished in 12 s', tone: 'success' });
    });
    expect(document.querySelector('.island-peek-title')?.textContent).toContain('Finished in 12 s');
  });

  it('keeps a toast that stays until dismissed in view, with its actions and a close button', () => {
    vi.useFakeTimers();
    const showNode = vi.fn();
    render(<DynamicIsland workflow={workflow} systemStats={false} />);
    act(() => {
      notify({
        id: 'run:r1', tone: 'error', duration: 0, title: 'Math failed: Division by zero',
        actions: [{ label: 'Show node', onClick: showNode, dismiss: true }],
      });
    });
    act(() => { vi.advanceTimersByTime(30_000); });
    expect(document.querySelector('.island-peek-title')?.textContent).toContain('Math failed: Division by zero');

    fireEvent.click(screen.getByRole('button', { name: 'Show node' }));
    expect(showNode).toHaveBeenCalledWith('run:r1');
    // The action asked to close the toast once it ran.
    expect(document.querySelector('.island-peek')).toBeNull();
    expect(document.querySelector('.island-badge')).toBeNull();
  });

  it('dismisses a lasting toast from the peek', () => {
    render(<DynamicIsland workflow={workflow} systemStats={false} />);
    act(() => { notify({ id: 'run:r1', tone: 'error', duration: 0, title: 'Math failed' }); });
    fireEvent.click(screen.getByRole('button', { name: /dismiss/i }));
    expect(document.querySelector('.island-badge')).toBeNull();
  });

  it('peeks again when a toast is updated in place into another kind', () => {
    vi.useFakeTimers();
    render(<DynamicIsland workflow={workflow} systemStats={false} />);
    act(() => { notify({ id: 'run:r1', tone: 'success', title: 'Copied' }); });
    act(() => { vi.advanceTimersByTime(6_000); });
    expect(document.querySelector('.island-peek')).toBeNull();
    act(() => { notify({ id: 'run:r1', tone: 'error', duration: 0, title: 'Math failed' }); });
    expect(document.querySelector('.island-peek-title')?.textContent).toContain('Math failed');
    act(() => { updateNotification('run:r1', { title: 'Math failed: Division by zero' }); });
    expect(document.querySelector('.island-peek-title')?.textContent).toContain('Division by zero');
  });

  it('shows and announces a failure of a run whose message sits behind a newer one', () => {
    render(<DynamicIsland workflow={workflow} systemStats={false} />);
    act(() => {
      notify({ id: 'run:a', tone: 'loading', title: 'Running A', duration: 0 });
      notify({ id: 'run:b', tone: 'info', title: 'Queued (1 ahead)', duration: 0 });
    });
    expect(document.querySelector('.island-peek-title')?.textContent).toContain('Queued (1 ahead)');

    act(() => { notify({ id: 'run:a', tone: 'error', title: 'Math failed: Division by zero', duration: 0 }); });
    const live = document.querySelector('.island[role="status"][aria-live="polite"]');
    expect(live?.querySelector('.island-peek-title')?.textContent).toContain('Math failed: Division by zero');
    // Still one message per run.
    expect(document.querySelector('.island-badge')?.textContent).toBe('2 notifications');
  });

  it('peeks the failure again from the pill when the run turns failed behind a newer message', () => {
    vi.useFakeTimers();
    render(<DynamicIsland workflow={workflow} systemStats={false} />);
    act(() => {
      notify({ id: 'run:a', tone: 'loading', title: 'Running A', duration: 0 });
      notify({ id: 'saved', tone: 'success', title: 'Saved' });
    });
    act(() => { vi.advanceTimersByTime(6_000); });
    expect(document.querySelector('.island-peek')).toBeNull();

    act(() => { updateNotification('run:a', { tone: 'error', title: 'Math failed' }); });
    expect(document.querySelector('.island-peek-title')?.textContent).toContain('Math failed');
  });

  it('does not peek an older message that only came to the front because the newest was dismissed', () => {
    vi.useFakeTimers();
    render(<DynamicIsland workflow={workflow} systemStats={false} />);
    act(() => {
      notify({ id: 'older', tone: 'info', title: 'Older', duration: 60_000 });
      notify({ id: 'newer', tone: 'success', title: 'Newer', duration: 3_000 });
    });
    expect(document.querySelector('.island-peek-title')?.textContent).toContain('Newer');
    // "Newer" goes after 3 s; the peek still folds at the usual 5 s.
    act(() => { vi.advanceTimersByTime(6_000); });
    expect(document.querySelector('.island-badge')?.textContent).toBe('1 notification');
    expect(document.querySelector('.island-peek')).toBeNull();
  });

  it('shows a toast pushed again under its id (a second refused link) for the usual time from the second push', () => {
    vi.useFakeTimers();
    render(<DynamicIsland workflow={workflow} systemStats={false} />);
    act(() => { toast.warning('first', { id: 'x' }); });
    act(() => { vi.advanceTimersByTime(4_000); });
    act(() => { toast.warning('second', { id: 'x' }); });
    expect(document.querySelector('.island-peek-title')?.textContent).toContain('second');
    act(() => { vi.advanceTimersByTime(4_900); });
    expect(document.querySelector('.island-peek-title')?.textContent).toContain('second');
    act(() => { vi.advanceTimersByTime(200); });
    expect(document.querySelector('.island-peek')).toBeNull();
  });

  it('keeps quiet when a timed toast whose peek folded only has its progress or message updated', () => {
    vi.useFakeTimers();
    render(<DynamicIsland workflow={workflow} systemStats={false} />);
    act(() => { notify({ id: 'p', tone: 'info', title: 'Working', duration: 60_000 }); });
    act(() => { vi.advanceTimersByTime(6_000); });
    expect(document.querySelector('.island-peek')).toBeNull();
    expect(document.querySelector('.island-badge')?.textContent).toBe('1 notification');
    act(() => { updateNotification('p', { progress: 50 }); });
    act(() => { updateNotification('p', { message: 'step 2' }); });
    expect(document.querySelector('.island-peek')).toBeNull();
  });
});

describe('toast service', () => {
  beforeEach(() => {
    apiMocks.apiGet.mockRejectedValue(new Error('no backend'));
    dismissAllNotifications();
  });
  afterEach(() => {
    act(() => dismissAllNotifications());
    vi.useRealTimers();
  });

  it('updates a toast in place when it is shown again under the same id', () => {
    render(<DynamicIsland workflow={workflow} systemStats={false} />);
    act(() => {
      toast.loading('Uploading reads.fastq', { id: 'upload' });
      toast.info('Queued run 2');
      toast.success('Uploaded reads.fastq', { id: 'upload', message: '12 MB' });
    });
    const shown = getNotificationsSnapshot();
    expect(shown.map(n => n.id).filter(id => id === 'upload')).toHaveLength(1);
    // Updated where it was: the newer toast stays in front of it.
    expect(shown[0].title).toBe('Queued run 2');
    expect(shown[1]).toMatchObject({ id: 'upload', title: 'Uploaded reads.fastq', tone: 'success', message: '12 MB' });
    expect(document.querySelector('.island-badge')?.textContent).toBe('2 notifications');
  });

  it('keeps a toast with no duration until it is dismissed, also an error', () => {
    vi.useFakeTimers();
    render(<DynamicIsland workflow={workflow} systemStats={false} />);
    act(() => {
      toast.info('Waiting for a worker', { id: 'wait', duration: null });
      toast.error('Run failed', { id: 'failed', duration: null });
      toast.error('Timed failure', { id: 'timed' });
    });
    act(() => { vi.advanceTimersByTime(60_000); });
    expect(getNotificationsSnapshot().map(n => n.id)).toEqual(['failed', 'wait']);
    expect(getNotificationsSnapshot().every(n => n.expiresAt === null)).toBe(true);

    // A timed toast can be made to stay, too.
    act(() => { toast.info('Short', { id: 'short', duration: 1000 }); });
    act(() => { updateNotification('short', { duration: null }); });
    act(() => { vi.advanceTimersByTime(5_000); });
    expect(getNotificationsSnapshot().map(n => n.id)).toContain('short');

    act(() => { dismissNotification('wait'); });
    expect(getNotificationsSnapshot().map(n => n.id)).not.toContain('wait');
  });

  it('shows the description under the title in the peek, in the element clamped to three lines', () => {
    render(<DynamicIsland workflow={workflow} systemStats={false} />);
    const description = 'Line one of a long description. '.repeat(12);
    act(() => { toast.warning('Disk almost full', { message: description }); });
    const message = document.querySelector('.island-peek-open .island-peek-line.is-message');
    expect(message?.textContent).toBe(description);
    expect(message?.previousElementSibling).toHaveClass('island-peek-title');
  });
});

describe('DynamicIsland i18n', () => {
  it('has island keys in both locales', () => {
    for (const [locale, messages] of [['en', en], ['es', es]] as const) {
      expect(messages.island.notificationsTitle, `${locale} locale`).toBeTruthy();
    }
  });
});
