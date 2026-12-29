import { beforeEach, describe, expect, it, vi } from 'vitest';

const websiteMocks = vi.hoisted(() => ({ presignCloudUpload: vi.fn(), call: vi.fn() }));
const clientMocks = vi.hoisted(() => {
  class ApiError extends Error {
    constructor(message: string, public status: number, public statusText: string, public body: unknown) {
      super(message);
    }
  }
  return { ApiError, apiGet: vi.fn(), apiPost: vi.fn(), apiRequest: vi.fn() };
});
const transferMocks = vi.hoisted(() => ({
  addTransfer: vi.fn(),
  updateTransfer: vi.fn(),
  newTransferId: vi.fn(() => 'transfer-1'),
}));

vi.mock('../api/website', () => websiteMocks);
vi.mock('../api/client', () => clientMocks);
vi.mock('../state/transfers', () => transferMocks);

import { localDirectorySize, uploadWorkspaceDirectoryToCloud } from '../api/cloudFiles';

const prepared = { archive_id: 'archive-1', size: 2048, entries: 4, name: 'reads.tar' };

function protectedFileError(name: string) {
  return new clientMocks.ApiError('HTTP 403 Forbidden (/api/workspace/cloud-directory-archive)', 403, 'Forbidden', {
    detail: `Directory contains a protected file: ${name}`,
  });
}

describe('folder inputs staged for a cloud run', () => {
  beforeEach(async () => {
    vi.clearAllMocks();
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    websiteMocks.presignCloudUpload.mockResolvedValue({ url: 'https://storage.example.test/upload', key: 'uploads/team/reads.tar' });
    websiteMocks.call.mockResolvedValue({ key: 'uploads/team/reads.tar' });
    clientMocks.apiGet.mockResolvedValue({ direction: 'upload', name: 'reads.tar', loaded: 2048, total: 2048, status: 'done' });
  });

  it('says which hidden entries the upload leaves out', async () => {
    clientMocks.apiPost.mockImplementation(async (path: string) => path === '/workspace/cloud-directory-archive'
      ? { ...prepared, excluded: 5, excluded_paths: ['.git', '.DS_Store', '.cache', 'sub/.hidden', '.venv'] }
      : { transfer_id: 'backend-transfer', total: 2048 });

    await expect(uploadWorkspaceDirectoryToCloud('workspace/reads', 'reads')).resolves.toBe('uploads/team/reads.tar');

    expect(transferMocks.updateTransfer).toHaveBeenCalledWith('transfer-1', {
      total: 2048, note: '5 hidden items are not uploaded: .git, .DS_Store, .cache, …',
    });
  });

  it('adds no note when nothing is left out', async () => {
    clientMocks.apiPost.mockImplementation(async (path: string) => path === '/workspace/cloud-directory-archive'
      ? { ...prepared, excluded: 0, excluded_paths: [] }
      : { transfer_id: 'backend-transfer', total: 2048 });

    await uploadWorkspaceDirectoryToCloud('workspace/reads', 'reads');

    expect(transferMocks.updateTransfer).toHaveBeenCalledWith('transfer-1', { total: 2048, note: undefined });
  });

  it('shows the protected file that stopped the folder upload', async () => {
    clientMocks.apiPost.mockRejectedValueOnce(protectedFileError('.env'));

    await expect(uploadWorkspaceDirectoryToCloud('workspace/reads', 'reads')).resolves.toBeNull();

    expect(transferMocks.updateTransfer).toHaveBeenCalledWith('transfer-1', {
      status: 'error', error: 'Directory contains a protected file: .env',
    });
  });

  it('reports the protected file when the folder is first inspected', async () => {
    clientMocks.apiPost.mockRejectedValueOnce(protectedFileError('keys/id_rsa'));

    await expect(localDirectorySize('workspace/reads')).rejects.toThrow('Directory contains a protected file: keys/id_rsa');
  });
});
