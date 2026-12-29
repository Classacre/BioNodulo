// Reads a file of the team's cloud storage to show it, and hands it out whole.
// Loaded on first use, by the Files panel and the preview window.
import type { CloudFile } from '@bionodulo/contract';
import { apiRequest } from '../../api/client';
import { startCloudDownload } from '../../api/cloudFiles';
import { getCloudOutputPreview } from '../../api/website';
import { firstBytes } from '../../components/modals/fileStart';
import i18n from '../../i18n';
import { getMcpRuntime } from '../../mcp/runtime';
import '../../i18n/locales/en-surfaces/cloudPreview';
import '../../i18n/locales/en-surfaces/transfers';

/** `hosted`: this page is one of the website, which the storage lets read. */
async function uploadAnswer(url: string, hosted: boolean, signal: AbortSignal): Promise<Response> {
  if (!hosted) return apiRequest('/workspace/cloud-read', { method: 'POST', json: { url }, signal });
  const response = await fetch(url, { credentials: 'omit', redirect: 'error', referrerPolicy: 'no-referrer', signal });
  if (!response.ok) throw new Error(`The storage answered ${response.status}`);
  return response;
}

/**
 * The start of a file. A result of a run comes through the website's checked
 * preview, as in the list of runs. An upload has no such way: it is read from
 * the address the list gave for its download, by the page itself or, where the
 * storage does not let the page in, by the backend of the desktop app.
 * `whole`: for a file that is of use only as a whole, as a picture is.
 */
export async function readCloudFile(
  file: CloudFile, { hosted, whole, signal }: { hosted: boolean; whole: boolean; signal: AbortSignal },
): Promise<{ bytes: Uint8Array<ArrayBuffer>; cut: boolean }> {
  if (file.source === 'output' && file.runId) {
    const blob = await getCloudOutputPreview(file.runId, file.key, signal, file.key.split('/')[0]);
    if (blob.size !== file.size) throw new Error(i18n.t('cloudPreview.sizeMismatch'));
    return { bytes: new Uint8Array(await blob.arrayBuffer()), cut: false };
  }
  if (!file.url) throw new Error(i18n.t('transfers.noDownloadLink'));
  try {
    return await firstBytes(await uploadAnswer(file.url, hosted, signal), whole);
  } catch (error) {
    // The address is good for a quarter of an hour, and what the storage answers is for machines.
    throw signal.aborted ? error : new Error(i18n.t('cloudPreview.fileFailed'));
  }
}

/** `hosted` as above: there the browser saves the file, in the desktop app the backend puts it into the workspace. */
export async function downloadCloudFile(file: CloudFile, hosted: boolean): Promise<void> {
  const runtime = getMcpRuntime();
  if (!runtime && !hosted) return startCloudDownload(file);
  if (!file.url) throw new Error(i18n.t('transfers.noDownloadLink'));
  if (runtime) {
    await runtime.openLink(file.url);
    return undefined;
  }
  const link = document.createElement('a');
  link.href = file.url;
  link.download = file.name;
  link.rel = 'noopener noreferrer';
  link.click();
  return undefined;
}
