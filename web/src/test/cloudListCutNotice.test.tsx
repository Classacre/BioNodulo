// The website lists at most 2,000 of a team's files, in storage key order. A
// list that was cut says so, in the Files panel and in a node's file picker,
// so a person who does not find a file knows why.
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CloudFile } from '@bionodulo/contract';
import ParamControl from '../components/canvas/ParamControl';
import WorkspacePanel from '../components/panels/WorkspacePanel';
import { setLanguage } from '../i18n';
import { cloudConfigAtom, type CloudConfig } from '../state/appAtoms';

const cloud = vi.hoisted(() => ({ listCloudFiles: vi.fn() }));
vi.mock('../api/cloudFileList', async importOriginal => ({ ...(await importOriginal<typeof import('../api/cloudFileList')>()), listCloudFiles: cloud.listCloudFiles }));

const uploads: CloudFile[] = [
  { key: 'uploads/team/a__reads_R1.fastq', name: 'reads_R1.fastq', size: 10, updatedAt: '2026-12-01T00:00:00.000Z', source: 'upload', runId: null },
  { key: 'uploads/team/b__reads_R2.fastq', name: 'reads_R2.fastq', size: 10, updatedAt: '2026-12-01T00:00:00.000Z', source: 'upload', runId: null },
];
const CUT = /more files than this list shows \(2 shown\)/;

beforeAll(() => setLanguage('en'));
beforeEach(() => {
  getDefaultStore().set(cloudConfigAtom, {
    editorMode: true, user: { id: 'user', name: 'Ada', email: '' }, team: { id: 'team', name: 'Lab' },
    accountUrl: null, clerkPublishableKey: null, oauth: null,
  } as CloudConfig);
});
afterEach(() => {
  cleanup();
  getDefaultStore().set(cloudConfigAtom, null);
  vi.clearAllMocks();
});

async function openPanel() {
  render(<WorkspacePanel onClose={() => undefined} />);
  await screen.findByText('reads_R1.fastq');
}

async function openPicker() {
  render(<ParamControl variant="node" pKey="file" spec={{ type: 'FILE' }} value="" optional={false} onCommit={() => undefined} />);
  fireEvent.click(screen.getByRole('button', { name: 'Browse for File' }));
  const picker = await screen.findByRole('dialog', { name: 'Choose a file' });
  await within(picker).findByRole('button', { name: 'reads_R1.fastq' });
  return picker;
}

describe('a cloud file list the website cut', () => {
  it('says so in the Files panel, with the number shown', async () => {
    cloud.listCloudFiles.mockResolvedValue({ files: uploads, truncated: true });
    await openPanel();
    expect(screen.getByRole('status')).toHaveTextContent(CUT);
  });

  it('says so in the file picker, with the number shown', async () => {
    cloud.listCloudFiles.mockResolvedValue({ files: uploads, truncated: true });
    const picker = await openPicker();
    expect(within(picker).getByRole('status')).toHaveTextContent(CUT);
  });

  it('says so in the file picker when none of the listed files can be chosen', async () => {
    cloud.listCloudFiles.mockResolvedValue({
      files: uploads.map(file => ({ ...file, verificationPending: true })), truncated: true,
    });
    render(<ParamControl variant="node" pKey="file" spec={{ type: 'FILE' }} value="" optional={false} onCommit={() => undefined} />);
    fireEvent.click(screen.getByRole('button', { name: 'Browse for File' }));
    const picker = await screen.findByRole('dialog', { name: 'Choose a file' });
    expect(await within(picker).findByRole('status')).toHaveTextContent(/more files than this list shows \(0 shown\)/);
    expect(within(picker).getByText('This folder is empty.')).toBeInTheDocument();
  });
});

describe('a whole cloud file list', () => {
  it('shows no such line in the Files panel', async () => {
    cloud.listCloudFiles.mockResolvedValue({ files: uploads, truncated: false });
    await openPanel();
    expect(screen.queryByText(CUT)).toBeNull();
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('shows no such line in the file picker', async () => {
    cloud.listCloudFiles.mockResolvedValue({ files: uploads, truncated: false });
    const picker = await openPicker();
    expect(within(picker).queryByText(CUT)).toBeNull();
    expect(within(picker).queryByRole('status')).toBeNull();
  });
});
