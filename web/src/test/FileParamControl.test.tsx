import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import ParamControl from '../components/canvas/ParamControl';
import { isFileParamSpec, WORKSPACE_FILE_DRAG } from '../components/canvas/FileParamControl';
import { setLanguage } from '../i18n';
import { cloudConfigAtom, type CloudConfig } from '../state/appAtoms';
import type { InputSpec } from '../types';
// The picker loads on the first Browse and the website's file list with the first cloud
// list. Both are loaded here, where no case waits a limited time for them.
import '../components/canvas/WorkspaceFilePicker';
import '../api/cloudFileList';

const api = vi.hoisted(() => ({ apiGet: vi.fn() }));
vi.mock('../api/client', async importOriginal => ({ ...(await importOriginal<typeof import('../api/client')>()), apiGet: api.apiGet }));
const website = vi.hoisted(() => ({ listCloudFiles: vi.fn() }));
vi.mock('../api/cloudFileList', async importOriginal => ({ ...(await importOriginal<typeof import('../api/cloudFileList')>()), listCloudFiles: website.listCloudFiles }));

beforeAll(() => setLanguage('en'));
beforeEach(() => {
  api.apiGet.mockImplementation(async (path: string) => {
    const folder = new URL(path, 'http://host').searchParams.get('path');
    return folder === 'reads'
      ? { path: 'reads', entries: [
        { name: 'sample_R1.fastq.gz', path: 'reads\\sample_R1.fastq.gz', type: 'file' },
        { name: 'sample_R2.fastq.gz', path: 'reads\\sample_R2.fastq.gz', type: 'file' },
      ] }
      : { path: '.', entries: [
        { name: 'notes.txt', path: 'notes.txt', type: 'file' },
        { name: 'reads', path: 'reads', type: 'directory' },
        { name: '.cache', path: '.cache', type: 'directory' },
      ] };
  });
});
afterEach(() => {
  cleanup();
  getDefaultStore().set(cloudConfigAtom, null);
  vi.clearAllMocks();
});

const file: InputSpec = { type: 'FILE' };

function fileField(spec: InputSpec = file) {
  const onCommit = vi.fn();
  const onCanvasDrop = vi.fn();
  render(
    <div onDrop={onCanvasDrop}>
      <ParamControl variant="node" pKey="file" spec={spec} value="" optional={false} onCommit={onCommit} />
    </div>,
  );
  return { onCommit, onCanvasDrop, field: screen.getByLabelText('File') };
}

function dataTransfer(path: string) {
  return { types: [WORKSPACE_FILE_DRAG, 'text/plain'], getData: (type: string) => (type === WORKSPACE_FILE_DRAG ? path : ''), dropEffect: 'none' };
}

describe('a file parameter', () => {
  it('is a path field with Browse for files and for text parameters marked as a file or a folder', () => {
    expect(isFileParamSpec({ type: 'FILE' })).toBe(true);
    expect(isFileParamSpec({ type: 'STRING', accept: '.fastq,.fq' })).toBe(true);
    expect(isFileParamSpec({ type: 'STRING', directory: true })).toBe(true);
    expect(isFileParamSpec({ type: 'STRING' })).toBe(false);
    fileField();
    expect(screen.getByRole('button', { name: 'Browse for File' })).toHaveTextContent('Browse');
  });

  it('fills the path chosen with Browse: folders open with a click, a file is chosen with a click', async () => {
    const { onCommit, field } = fileField();
    fireEvent.click(screen.getByRole('button', { name: 'Browse for File' }));
    const picker = await screen.findByRole('dialog', { name: 'Choose a file' });
    expect(api.apiGet).toHaveBeenCalledWith('/workspace/files?path=');
    // Folders first; hidden files stay hidden.
    await waitFor(() => expect(within(picker).getAllByRole('button').map(button => button.textContent))
      .toEqual(expect.arrayContaining(['reads', 'notes.txt'])));
    expect(within(picker).queryByText('.cache')).toBeNull();

    fireEvent.click(within(picker).getByRole('button', { name: 'reads' }));
    await within(picker).findByRole('button', { name: 'sample_R1.fastq.gz' });
    expect(within(picker).getByText('/reads')).toBeInTheDocument();
    fireEvent.change(within(picker).getByRole('searchbox', { name: 'Filter' }), { target: { value: 'r2' } });
    expect(within(picker).queryByRole('button', { name: 'sample_R1.fastq.gz' })).toBeNull();
    fireEvent.click(within(picker).getByRole('button', { name: 'sample_R2.fastq.gz' }));

    expect(onCommit).toHaveBeenCalledExactlyOnceWith('reads/sample_R2.fastq.gz');
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(field).toHaveValue('reads/sample_R2.fastq.gz');
  });

  it('goes up a folder and is closed with Cancel without writing anything', async () => {
    const { onCommit } = fileField();
    fireEvent.click(screen.getByRole('button', { name: 'Browse for File' }));
    const picker = await screen.findByRole('dialog', { name: 'Choose a file' });
    const up = within(picker).getByRole('button', { name: 'Up one folder' });
    await waitFor(() => expect(up).toBeDisabled());
    fireEvent.click(await within(picker).findByRole('button', { name: 'reads' }));
    await waitFor(() => expect(up).toBeEnabled());
    fireEvent.click(up);
    await within(picker).findByRole('button', { name: 'notes.txt' });
    fireEvent.click(within(picker).getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(onCommit).not.toHaveBeenCalled();
  });

  it('chooses a folder for a folder parameter', async () => {
    const { onCommit } = fileField({ type: 'STRING', directory: true });
    fireEvent.click(screen.getByRole('button', { name: 'Browse for File' }));
    const picker = await screen.findByRole('dialog', { name: 'Choose a folder' });
    expect(await within(picker).findByRole('button', { name: 'notes.txt' })).toBeDisabled();
    fireEvent.click(within(picker).getByRole('button', { name: 'reads' }));
    await within(picker).findByRole('button', { name: 'sample_R1.fastq.gz' });
    fireEvent.click(within(picker).getByRole('button', { name: 'Use this folder' }));
    expect(onCommit).toHaveBeenCalledExactlyOnceWith('reads');
  });

  it('lists the uploaded files in the cloud editor', async () => {
    getDefaultStore().set(cloudConfigAtom, { editorMode: true } as CloudConfig);
    website.listCloudFiles.mockResolvedValue({ files: [
      { key: 'uploads/team/reads.fastq', name: 'reads.fastq', size: 10, updatedAt: '', url: '' },
      { key: 'outputs/run/report.html', name: 'report.html', size: 10, updatedAt: '', url: '' },
    ], truncated: false });
    const { onCommit } = fileField();
    fireEvent.click(screen.getByRole('button', { name: 'Browse for File' }));
    const picker = await screen.findByRole('dialog', { name: 'Choose a file' });
    fireEvent.click(await within(picker).findByRole('button', { name: 'reads.fastq' }));
    expect(within(picker).queryByText('report.html')).toBeNull();
    expect(onCommit).toHaveBeenCalledExactlyOnceWith('uploads/team/reads.fastq');
    expect(api.apiGet).not.toHaveBeenCalled();
  });

  it('leaves out an upload whose verification is pending, as the Workspace panel does not let it be dragged', async () => {
    getDefaultStore().set(cloudConfigAtom, { editorMode: true } as CloudConfig);
    website.listCloudFiles.mockResolvedValue({ files: [
      { key: 'uploads/team/reads.fastq', name: 'reads.fastq', size: 10, updatedAt: '', url: '' },
      { key: 'uploads/team/pending.fastq', name: 'pending.fastq', size: 10, updatedAt: '', url: '', verificationPending: true },
    ], truncated: false });
    fileField();
    fireEvent.click(screen.getByRole('button', { name: 'Browse for File' }));
    const picker = await screen.findByRole('dialog', { name: 'Choose a file' });
    await within(picker).findByRole('button', { name: 'reads.fastq' });
    expect(within(picker).queryByText('pending.fastq')).toBeNull();
    expect(within(picker).getAllByRole('button', { name: /\.fastq$/ })).toHaveLength(1);
  });

  it('fills the path of a Workspace row dropped on it, outlined while it is over it, and keeps the drop from the canvas', () => {
    const { onCommit, onCanvasDrop, field } = fileField();
    const target = field.closest('.bio-file-field')!;
    fireEvent.dragEnter(target, { dataTransfer: dataTransfer('reads/sample_R1.fastq.gz') });
    expect(target).toHaveClass('is-drop-target');
    fireEvent.drop(target, { dataTransfer: dataTransfer('reads/sample_R1.fastq.gz') });
    expect(target).not.toHaveClass('is-drop-target');
    expect(onCommit).toHaveBeenCalledExactlyOnceWith('reads/sample_R1.fastq.gz');
    expect(field).toHaveValue('reads/sample_R1.fastq.gz');
    expect(onCanvasDrop).not.toHaveBeenCalled();
  });

  it('leaves anything else that is dragged to the canvas', () => {
    const { onCommit, onCanvasDrop, field } = fileField();
    const target = field.closest('.bio-file-field')!;
    const other = { types: ['Files'], getData: () => '', dropEffect: 'none' };
    fireEvent.dragEnter(target, { dataTransfer: other });
    expect(target).not.toHaveClass('is-drop-target');
    act(() => { fireEvent.drop(target, { dataTransfer: other }); });
    expect(onCommit).not.toHaveBeenCalled();
    expect(onCanvasDrop).toHaveBeenCalledOnce();
  });
});
