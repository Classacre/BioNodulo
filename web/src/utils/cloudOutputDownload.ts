import type { RunOutput } from '@bionodulo/contract';
import { getCloudSession } from '../api/session';
import { safeHttpsUrl } from '../mcp/hostUtils';
import { getMcpRuntime } from '../mcp/runtime';
import type { RunRecord } from '../types';

/** Open a fresh, manifest-verified attachment URL without buffering file bytes.
 * The server signs Content-Disposition: attachment so cross-origin files also
 * download when browsers ignore the anchor's download attribute.
 *
 * In the desktop app, whose window goes nowhere but to the app itself, and in
 * one opened on this computer, the backend saves the file into the workspace
 * instead, in a folder of the run. The transfer tells how that goes and where
 * the file is; this returns once it is under way.
 */
export async function openVerifiedCloudDownload(output: RunOutput, run?: Pick<RunRecord, 'run_id' | 'workflow_name'>): Promise<void> {
  const url = safeHttpsUrl(output.url);
  const runtime = getMcpRuntime();
  if (runtime) {
    await runtime.openLink(url);
    return;
  }
  if (run && getCloudSession().kind === 'bearer') {
    const { startCloudDownload } = await import('../api/cloudFiles');
    void startCloudDownload({ name: output.name, size: output.size, url }, `${run.workflow_name} ${run.run_id.slice(0, 8)}`.trim());
    return;
  }
  const basename = output.name.split(/[\\/]/).pop() || 'download';
  const filename = Array.from(basename).filter(character => character.charCodeAt(0) >= 32 && character.charCodeAt(0) !== 127).join('').trim() || 'download';
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.rel = 'noopener noreferrer';
  link.referrerPolicy = 'no-referrer';
  link.style.display = 'none';
  document.body.appendChild(link);
  try {
    link.click();
  } finally {
    link.remove();
  }
}
