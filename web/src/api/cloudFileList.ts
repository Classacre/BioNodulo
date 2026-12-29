// The team's cloud files as the editor reads them: the listing the Files
// panel and a node's file picker show, and the check a hosted run makes of
// the uploads it names. Loaded on first use, not with the editor.
//
// The website lists at most CLOUD_FILE_LIST_MAX files, in storage key order,
// and an upload key starts with a random id: a large team's listing is a
// random share of its uploads. So the listing says when it was cut, and a run
// asks the website about its own keys (POST /api/files/verify) instead of
// looking for them in the listing.
import type { CloudFile, CloudFilePage, UploadKeyList } from '@bionodulo/contract';
import { isUsableCloudUpload } from '../utils/workspacePaths';
import { call, WebsiteApiError, websiteRequest } from './website';

/** The most files one listing holds, as on the website's Files page. */
export const CLOUD_FILE_LIST_MAX = 2000;
/** Pages one listing reads at most: a page can come back short, or empty, while more remain. */
const CLOUD_FILE_LIST_PAGES = 50;

export interface CloudFileListing {
  files: CloudFile[];
  /** The team holds more files than the listing: it stopped at CLOUD_FILE_LIST_MAX or at its page bound. */
  truncated: boolean;
}

/**
 * The team's stored files (uploads and run outputs, with presigned download
 * urls), newest first. The website answers a page at a time; the listing
 * follows its cursor until it has them all or CLOUD_FILE_LIST_MAX of them.
 */
export async function listCloudFiles(): Promise<CloudFileListing> {
  const files: CloudFile[] = [];
  let query = '';
  let truncated = false;
  for (let page = 0; page < CLOUD_FILE_LIST_PAGES; page += 1) {
    const response = await websiteRequest(`/files${query}`);
    const body = await response.json().catch(() => null) as CloudFilePage | null;
    if (!response.ok || !body?.success || !Array.isArray(body.data)) {
      throw new WebsiteApiError(body?.error || `Website API /files failed (${response.status})`, response.status);
    }
    const room = CLOUD_FILE_LIST_MAX - files.length;
    files.push(...body.data.slice(0, room));
    const next = body.truncated ? body.nextCursor : null;
    truncated = Boolean(next) || body.data.length > room;
    if (!next || files.length >= CLOUD_FILE_LIST_MAX) break;
    query = `?${new URLSearchParams({ cursor: next, limit: String(CLOUD_FILE_LIST_MAX - files.length) })}`;
  }
  // Each page is newest first; so is the whole listing.
  files.sort((a, b) => String(b.updatedAt ?? '').localeCompare(String(a.updatedAt ?? '')));
  return { files, truncated };
}

/** Keys one check names at most, as the website accepts them. */
const VERIFY_BATCH = 256;
/** The longest key the website accepts. */
const MAX_KEY_LENGTH = 4096;
/** What an MCP host's transport answers for a website route that is not one of its routes. */
const UNKNOWN_TO_HOST = 'Unsupported editor operation';

/** A website deployed before the check: it has no such route, or its MCP transport does not offer it. */
function websiteLacksCheck(error: unknown): boolean {
  return (error instanceof WebsiteApiError && error.status === 404)
    || (error instanceof Error && error.message === UNKNOWN_TO_HOST);
}

/**
 * The keys among `keys` that are verified uploads of the team the caller may
 * run. A value that cannot be an upload key is not sent and is not in the
 * answer. Any other failure of the check throws: an unreachable store does not
 * make a file unverified.
 */
export async function verifyCloudUploads(keys: readonly string[]): Promise<Set<string>> {
  const asked = [...new Set(keys)].filter(key => key.startsWith('uploads/') && key.length <= MAX_KEY_LENGTH);
  const verified = new Set<string>();
  if (asked.length === 0) return verified;
  try {
    for (let start = 0; start < asked.length; start += VERIFY_BATCH) {
      const body: UploadKeyList = { keys: asked.slice(start, start + VERIFY_BATCH) };
      const answer = await call<UploadKeyList>('/files/verify', { method: 'POST', body: JSON.stringify(body) });
      if (!Array.isArray(answer?.keys)) throw new Error('The website answered the upload check without a key list.');
      for (const key of answer.keys) verified.add(key);
    }
  } catch (error) {
    if (!websiteLacksCheck(error)) throw error;
    // Both editors are built into the website that serves the check, so only
    // a page left open across a rollback of the website gets here: it checks
    // the way it did before, against the listing.
    const { files } = await listCloudFiles();
    for (const file of files) if (isUsableCloudUpload(file)) verified.add(file.key);
  }
  return new Set(asked.filter(key => verified.has(key)));
}
