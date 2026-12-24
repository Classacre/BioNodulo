import { beforeEach, describe, expect, it, vi } from 'vitest';

const websiteMocks = vi.hoisted(() => ({ presignCloudUpload: vi.fn(), call: vi.fn() }));
const clientMocks = vi.hoisted(() => ({
  ApiError: class ApiError extends Error {},
  apiGet: vi.fn(),
  apiPost: vi.fn(),
  apiRequest: vi.fn(),
}));
const transferMocks = vi.hoisted(() => ({
  addTransfer: vi.fn(),
  updateTransfer: vi.fn(),
  newTransferId: vi.fn(() => 'transfer-1'),
}));

vi.mock('../api/website', () => websiteMocks);
vi.mock('../api/client', () => clientMocks);
vi.mock('../state/transfers', () => transferMocks);

import i18n from '../i18n';
import es from '../i18n/locales/es';
import { localFileSize, startCloudDownload, uploadWorkspaceFileToCloud } from '../api/cloudFiles';

const KEY = 'uploads/team/id__reads.fastq';

describe('a workspace file the desktop sends to the cloud through its backend', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    clientMocks.apiRequest.mockResolvedValue(new Response(null, { headers: { 'content-length': '944' } }));
    websiteMocks.presignCloudUpload.mockResolvedValue({ url: 'https://storage.example.test/upload', key: KEY, method: 'PUT' });
    clientMocks.apiPost.mockResolvedValue({ transfer_id: 'backend-transfer', total: 944 });
    clientMocks.apiGet.mockResolvedValue({ direction: 'upload', name: 'reads.fastq', loaded: 944, total: 944, status: 'done' });
    websiteMocks.call.mockResolvedValue({ key: KEY });
  });

  it('is marked ready once the backend has sent its bytes, as a browser upload is', async () => {
    await expect(uploadWorkspaceFileToCloud('data/reads.fastq', 'reads.fastq')).resolves.toBe(KEY);

    expect(websiteMocks.presignCloudUpload).toHaveBeenCalledWith('reads.fastq', 'application/octet-stream', 944);
    expect(clientMocks.apiGet).toHaveBeenCalledWith('/workspace/cloud-transfer/backend-transfer');
    expect(websiteMocks.call).toHaveBeenCalledExactlyOnceWith('/files/complete', { method: 'POST', body: JSON.stringify({ key: KEY }) });
    expect(clientMocks.apiGet.mock.invocationCallOrder[0]).toBeLessThan(websiteMocks.call.mock.invocationCallOrder[0]);
  });

  it('gives no key when the upload cannot be marked ready, and says why', async () => {
    websiteMocks.call.mockRejectedValue(new Error('Uploaded object does not match its reservation'));

    await expect(uploadWorkspaceFileToCloud('data/reads.fastq', 'reads.fastq')).resolves.toBeNull();

    expect(transferMocks.updateTransfer).toHaveBeenLastCalledWith('transfer-1', {
      status: 'error', error: 'Uploaded object does not match its reservation',
    });
  });

  it('marks nothing ready when the transfer failed', async () => {
    clientMocks.apiGet.mockResolvedValue({ direction: 'upload', name: 'reads.fastq', loaded: 10, total: 944, status: 'error', error: 'Connection reset' });

    await expect(uploadWorkspaceFileToCloud('data/reads.fastq', 'reads.fastq')).resolves.toBeNull();

    expect(websiteMocks.call).not.toHaveBeenCalled();
  });

  it('takes the size of a workspace file from its Content-Length alone', async () => {
    clientMocks.apiRequest.mockResolvedValue(new Response(null, { headers: { 'x-bionodulo-file-size': '944' } }));
    await expect(localFileSize('data/reads.fastq')).rejects.toThrow('trustworthy size');

    clientMocks.apiRequest.mockResolvedValue(new Response(null, { headers: { 'content-length': '1024' } }));
    await expect(localFileSize('data/reads.fastq')).resolves.toBe(1024);
  });
});

describe('a cloud file the desktop saves through its backend', () => {
  it('says so, in the language of the editor, when the file came without a link', async () => {
    vi.clearAllMocks();
    i18n.addResourceBundle('es', 'translation', es);
    await i18n.changeLanguage('es');
    try {
      await startCloudDownload({ key: KEY, name: 'reads.fastq', size: 944, updatedAt: '' });
    } finally {
      await i18n.changeLanguage('en');
    }
    expect(clientMocks.apiPost).not.toHaveBeenCalled();
    expect(transferMocks.updateTransfer).toHaveBeenLastCalledWith('transfer-1', {
      status: 'error', error: 'No hay un enlace de descarga disponible para este archivo.',
    });
  });
});
