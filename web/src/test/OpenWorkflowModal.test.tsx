import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import OpenWorkflowModal from '../components/modals/OpenWorkflowModal';
import { setLanguage } from '../i18n';

const website = vi.hoisted(() => ({ listCloudWorkflows: vi.fn() }));
vi.mock('../api/website', () => website);
vi.mock('../state/logging', () => ({ logError: vi.fn() }));

describe('OpenWorkflowModal', () => {
  beforeEach(async () => {
    website.listCloudWorkflows.mockReset();
    await setLanguage('en');
  });

  it('says loading failed and offers a retry, instead of an empty list', async () => {
    website.listCloudWorkflows
      .mockRejectedValueOnce(new Error('network down'))
      .mockResolvedValueOnce([{ id: 'wf-1', name: 'RNA-seq', description: null }]);
    const onOpen = vi.fn();
    const onClose = vi.fn();
    render(<OpenWorkflowModal onOpen={onOpen} onNew={vi.fn()} onClose={onClose} />);

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load your saved workflows');
    expect(screen.queryByText(/No saved workflows yet/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    fireEvent.click(await screen.findByRole('button', { name: 'RNA-seq' }));
    expect(website.listCloudWorkflows).toHaveBeenCalledTimes(2);
    expect(onOpen).toHaveBeenCalledWith('wf-1');
    expect(onClose).toHaveBeenCalledOnce();
  });

  it('says there are no saved workflows when the list is empty', async () => {
    website.listCloudWorkflows.mockResolvedValueOnce([]);
    render(<OpenWorkflowModal onOpen={vi.fn()} onNew={vi.fn()} onClose={vi.fn()} />);
    expect(await screen.findByText(/No saved workflows yet/)).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
