// Where a file that was edited goes. The engine decides what may be written
// (bionodulo/api/services/workspace_write.py); this only knows the two ways.
import { ApiError, apiRequest } from '../../api/client';
import { uploadBrowserFileToCloud } from '../../api/cloudFiles';
import { fileSaved } from './savedFiles';

type Bytes = Uint8Array<ArrayBuffer>;

export interface FileTarget {
  /** Why the file itself stays as it is and only a copy is made. */
  copyOnly?: 'run' | 'cloud';
  /** Puts `bytes` in the place of the file, while it still holds `opened`. */
  save?: (bytes: Bytes, opened: Bytes) => Promise<'saved' | 'changed' | 'gone'>;
  /** The file as it is now. */
  read?: () => Promise<Bytes>;
  /** Makes a new file and says where it lies. */
  copy: (name: string, bytes: Bytes) => Promise<string>;
}

/** The folder of the workspace that copies of results go to (COPIES_FOLDER of the engine). */
const COPIES_FOLDER = 'uploads';

async function put(path: string, bytes: Bytes, opened?: Bytes): Promise<string> {
  const form = new FormData();
  form.append('path', path);
  form.append('file', new Blob([bytes]), 'file');
  if (opened) form.append('opened', new Blob([opened]), 'opened');
  const answer = await (await apiRequest('/workspace/file', { method: 'PUT', body: form })).json() as { path: string };
  fileSaved('workspace');
  return answer.path;
}

/** A file on this computer; `copyOnly` for one that belongs to a run. */
export function workspaceTarget(path: string, copyOnly?: 'run'): FileTarget {
  const slash = path.replace(/\\/g, '/').lastIndexOf('/');
  const folder = copyOnly ? `${COPIES_FOLDER}/` : path.slice(0, slash + 1);
  const copy: FileTarget['copy'] = (name, bytes) => put(folder + name, bytes);
  if (copyOnly) return { copyOnly, copy };
  return {
    copy,
    save: async (bytes, opened) => {
      try {
        await put(path, bytes, opened);
        return 'saved';
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) return 'changed';
        if (error instanceof ApiError && error.status === 404) return 'gone';
        throw error;
      }
    },
    read: async () => new Uint8Array(await (await apiRequest(`/workspace/download?path=${encodeURIComponent(path)}`, { cache: 'no-store' })).arrayBuffer()),
  };
}

/** A file of the team's cloud: a copy goes to its uploads, the way a chosen file does. */
export const cloudTarget: FileTarget = {
  copyOnly: 'cloud',
  copy: async (name, bytes) => {
    await uploadBrowserFileToCloud(new File([bytes], name));
    fileSaved('cloud');
    return name;
  },
};
