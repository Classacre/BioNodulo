// Cloud file transfer engine — BACKEND RELAY variant.
//
// The uploads bucket lets a page of any origin put a file with a presigned
// address (uploadBrowserFileToCloud), but only the website's own origins read
// one, and a page has no path to a workspace file. So the local backend
// performs these transfers server-side and we poll its progress registry. Uploads: presign against the cloud (Clerk-authed)
// -> hand the URL + local path to the backend -> it streams the file to S3
// -> the cloud marks the upload ready (finishUpload), as for a browser upload.
// Downloads: hand the presigned GET URL to the backend -> it saves under
// workspace/cloud-downloads/. Both feed the transfers store / minimizable window.
import type { CloudFile, UploadKey } from '@bionodulo/contract';
import { call, presignCloudUpload } from './website';
import { assertUploadOrigin } from '../mcp/hostUtils';
import { ApiError, apiGet, apiPost, apiRequest } from './client';
import { getCloudSession } from './session';
import i18n from '../i18n';
import '../i18n/locales/en-surfaces/transfers';
import {
  addTransfer, updateTransfer, newTransferId, type Transfer,
} from '../state/transfers';

interface BackendTransfer {
  direction: 'upload' | 'download';
  name: string;
  loaded: number;
  total: number;
  status: 'active' | 'done' | 'error';
  error?: string | null;
  /** Where a download is saved, relative to the workspace; final once it is done. */
  save_path?: string;
}

interface BackendTransferStart {
  transfer_id: string;
  total: number;
}

// A refused request carries its reason (for example the protected file that
// stopped a folder upload) in the response body, not in the status line.
function errMsg(e: unknown): string {
  if (e instanceof ApiError) {
    const detail = (e.body as { detail?: unknown } | null)?.detail;
    if (typeof detail === 'string' && detail.trim()) return detail;
  }
  // What fetch throws without an answer is the browser's own English.
  if (e instanceof TypeError) return i18n.t('errors.network');
  return e instanceof Error ? e.message : String(e);
}

interface DirectoryExclusions {
  /** Hidden entries left out of the upload. */
  excluded?: number;
  /** Up to 50 of them, relative to the folder. */
  excluded_paths?: string[];
}

const LISTED_EXCLUSIONS = 3;

/** One line naming the hidden entries a folder upload leaves out, if any. */
function exclusionNote(info: DirectoryExclusions): string | undefined {
  const count = info.excluded ?? 0;
  if (count <= 0) return undefined;
  const paths = info.excluded_paths ?? [];
  const names = paths.slice(0, LISTED_EXCLUSIONS).join(', ') + (count > LISTED_EXCLUSIONS ? ', …' : '');
  return i18n.t('transfers.hiddenNotUploaded', { count, names });
}

/**
 * Marks an upload ready once its bytes are in place: the website checks them
 * against what the upload was presigned for. Until then the file is shown to
 * its uploader only, as pending, and is no input for a run of the hosted editor.
 */
export function finishUpload(key: string): Promise<UploadKey> {
  return call<UploadKey>('/files/complete', { method: 'POST', body: JSON.stringify({ key }) });
}

/** The storage gave no answer to a file this page sent it: no connection, or its rules do not let this page in. */
export class StorageUnreachableError extends Error {}

/** Upload browser-selected bytes directly, then verify them before exposing the key. */
export async function uploadBrowserFileToCloud(file: File): Promise<string> {
  const contentType = file.type || 'application/octet-stream';
  // An MCP host lets the page send bytes only to the origins its resource names.
  const hostRelayed = getCloudSession().kind === 'none';
  const allowed = (document.querySelector<HTMLMetaElement>('meta[name="bionodulo-upload-origins"]')?.content ?? '')
    .split(/\s+/).filter(Boolean);
  if (hostRelayed && !allowed.length) throw new Error('Uploads are not enabled by this MCP host.');
  const presign = await presignCloudUpload(file.name, contentType, file.size);
  const url = hostRelayed ? assertUploadOrigin(presign.url, allowed) : presign.url;
  const response = await fetch(url, {
    method: 'PUT', headers: { 'Content-Type': contentType }, body: file,
    credentials: 'omit', redirect: 'error',
  }).catch((error: Error) => { throw new StorageUnreachableError(error.message); });
  if (!response.ok) throw new Error(`Upload failed (${response.status}). The file has not been marked ready.`);
  await finishUpload(presign.key);
  return presign.key;
}
const sleep = (ms: number) => new Promise<void>(r => setTimeout(r, ms));

/** EMA-smoothed bytes/sec tracker for the polled progress. */
function makeSpeedMeter() {
  let lastLoaded = 0;
  let lastTime = performance.now();
  let ema = 0;
  return (loaded: number): number => {
    const now = performance.now();
    const dt = (now - lastTime) / 1000;
    if (dt >= 0.2) {
      const inst = (loaded - lastLoaded) / dt;
      ema = ema === 0 ? inst : ema * 0.7 + inst * 0.3;
      lastLoaded = loaded;
      lastTime = now;
    }
    return Math.max(0, ema);
  };
}

/** Poll the backend transfer registry, mirroring progress into the store. */
async function pollBackendTransfer(backendId: string, storeId: string, fallbackTotal: number): Promise<boolean> {
  const speed = makeSpeedMeter();
  for (;;) {
    let p: BackendTransfer;
    try {
      p = await apiGet<BackendTransfer>(`/workspace/cloud-transfer/${backendId}`);
    } catch (e) {
      updateTransfer(storeId, { status: 'error', error: errMsg(e) });
      return false;
    }
    const total = p.total || fallbackTotal;
    updateTransfer(storeId, { loaded: p.loaded, total, speedBps: speed(p.loaded) });
    if (p.status === 'done') {
      updateTransfer(storeId, {
        status: 'done', loaded: total || p.loaded,
        ...(p.save_path ? { note: i18n.t('transfers.savedAs', { path: p.save_path }) } : {}),
      });
      return true;
    }
    if (p.status === 'error') { updateTransfer(storeId, { status: 'error', error: p.error || 'Transfer failed' }); return false; }
    await sleep(500);
  }
}

/**
 * Marks a relayed upload ready once the backend has sent its bytes. A transfer
 * whose upload cannot be marked ready failed: the website would not offer the
 * file as a run input.
 */
async function finishRelayedUpload(key: string, storeId: string): Promise<string | null> {
  try {
    await finishUpload(key);
    return key;
  } catch (e) {
    updateTransfer(storeId, { status: 'error', error: errMsg(e) });
    return null;
  }
}

/**
 * HEAD a local workspace file to get its size (for the presign size check and
 * the question before a run in the cloud) without downloading it.
 */
export async function localFileSize(path: string): Promise<number> {
  const res = await apiRequest(`/workspace/download?path=${encodeURIComponent(path)}`, { method: 'HEAD' });
  const raw = res.headers.get('content-length');
  const size = raw === null ? Number.NaN : Number(raw);
  if (!Number.isSafeInteger(size) || size < 0) {
    throw new Error(`Could not determine a trustworthy size for ${path}`);
  }
  return size;
}

/** Recursively inspect one local directory using the backend's bounded scanner. */
export async function localDirectorySize(path: string): Promise<number> {
  let result: { bytes: number; entries: number };
  try {
    result = await apiPost('/workspace/cloud-directory-info', { path });
  } catch (e) {
    throw new Error(errMsg(e));
  }
  if (!Number.isSafeInteger(result.bytes) || result.bytes < 0) {
    throw new Error(`Could not determine a trustworthy size for ${path}`);
  }
  return result.bytes;
}

/**
 * Upload a LOCAL workspace file to cloud storage via the backend relay. Presigns
 * against the cloud, then the local backend streams the bytes to S3. Returns the
 * object key, or null on failure. Shared by "Send to cloud" + Run-on-Cloud.
 */
export async function uploadWorkspaceFileToCloud(path: string, name: string): Promise<string | null> {
  const id = newTransferId();
  const t: Transfer = { id, name, direction: 'upload', status: 'active', loaded: 0, total: 0, speedBps: 0 };
  addTransfer(t);
  try {
    const size = await localFileSize(path);
    updateTransfer(id, { total: size });
    const { url, key } = await presignCloudUpload(name, 'application/octet-stream', size);
    const start = await apiPost<BackendTransferStart>('/workspace/cloud-upload', {
      path, url, content_type: 'application/octet-stream', expected_size: size,
    });
    const ok = await pollBackendTransfer(start.transfer_id, id, start.total || size);
    return ok ? await finishRelayedUpload(key, id) : null;
  } catch (e) {
    updateTransfer(id, { status: 'error', error: errMsg(e) });
    return null;
  }
}

interface PreparedDirectoryArchive extends DirectoryExclusions {
  archive_id: string;
  size: number;
  entries: number;
  name: string;
}

/**
 * Archive a LOCAL workspace directory deterministically, then relay that tar to
 * cloud storage. The worker expands it only after validating every member.
 */
export async function uploadWorkspaceDirectoryToCloud(
  path: string,
  name: string,
): Promise<string | null> {
  const id = newTransferId();
  const t: Transfer = {
    id,
    name,
    direction: 'upload',
    status: 'active',
    loaded: 0,
    total: 0,
    speedBps: 0,
  };
  addTransfer(t);
  let prepared: PreparedDirectoryArchive | null = null;
  let uploadStarted = false;
  try {
    prepared = await apiPost<PreparedDirectoryArchive>('/workspace/cloud-directory-archive', { path });
    updateTransfer(id, { total: prepared.size, note: exclusionNote(prepared) });
    const { url, key } = await presignCloudUpload(
      prepared.name || `${name}.tar`,
      'application/x-tar',
      prepared.size,
    );
    const start = await apiPost<BackendTransferStart>('/workspace/cloud-upload-directory', {
      archive_id: prepared.archive_id,
      url,
      content_type: 'application/x-tar',
      expected_size: prepared.size,
    });
    uploadStarted = true;
    const ok = await pollBackendTransfer(start.transfer_id, id, start.total || prepared.size);
    return ok ? await finishRelayedUpload(key, id) : null;
  } catch (e) {
    updateTransfer(id, { status: 'error', error: errMsg(e) });
    return null;
  } finally {
    if (prepared && !uploadStarted) {
      await apiPost('/workspace/cloud-directory-archive/discard', {
        archive_id: prepared.archive_id,
      }).catch(() => undefined);
    }
  }
}

/**
 * Download a cloud file to the local workspace (workspace/cloud-downloads/) via
 * the backend relay, which never replaces a file there: the finished transfer
 * says where this one was saved. `folder` puts it into a folder of its own
 * there. Resolves when saved (or failed).
 */
export async function startCloudDownload(file: Pick<CloudFile, 'name' | 'size' | 'url'>, folder?: string): Promise<void> {
  const id = newTransferId();
  addTransfer({ id, name: file.name, direction: 'download', status: 'active', loaded: 0, total: file.size, speedBps: 0 });
  try {
    if (!file.url) throw new Error(i18n.t('transfers.noDownloadLink'));
    const start = await apiPost<{ transfer_id: string; save_path: string }>('/workspace/cloud-download', {
      url: file.url, name: file.name, ...(folder ? { folder } : {}),
    });
    await pollBackendTransfer(start.transfer_id, id, file.size);
  } catch (e) {
    updateTransfer(id, { status: 'error', error: errMsg(e) });
  }
}
