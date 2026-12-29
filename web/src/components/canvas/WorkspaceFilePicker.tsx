// Choose a file (or a folder) for a parameter from the workspace: the same
// listing the Workspace panel shows (GET /workspace/files?path=), a filter
// box, folders opened by a click and a file chosen by a click, which hands
// back its workspace-relative path. A large folder shows its first few
// hundred entries and the filter finds the rest. In the cloud editor, which
// has no local workspace, it lists the uploaded files instead and hands back
// their key; a folder is there a .tar file, which a run unpacks.
import '../../styles/ux/node-body.css';
import '../../i18n/locales/en-surfaces/canvas';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import { apiGet } from '../../api/client';
import { getMcpRuntime } from '../../mcp/runtime';
import { useSetting } from '../../settings/store';
import { cloudConfigAtom } from '../../state/appAtoms';
import { logError } from '../../state/logging';
import { notifyCodeLoadFailure } from '../../utils/codeLoadNotice';
import { isUsableCloudUpload, workspaceRelativePath } from '../../utils/workspacePaths';
import Dialog from '../ui/Dialog';
import Icon from '../ui/Icon';

interface Entry {
  name: string;
  path: string;
  type: 'file' | 'directory';
}

function parentOf(path: string): string {
  const cut = path.lastIndexOf('/');
  return cut < 0 ? '' : path.slice(0, cut);
}

// A folder of per-sample files can hold thousands of entries: the list draws
// this many, and the filter finds the rest.
const PICKER_MAX_ROWS = 300;

const collator = new Intl.Collator();
/** Folders first, then by name; done once per listing, not on each keystroke. */
function sortEntries(entries: Entry[]): Entry[] {
  return entries.sort((a, b) => (a.type === b.type ? collator.compare(a.name, b.name) : a.type === 'directory' ? -1 : 1));
}

interface WorkspaceFilePickerProps {
  /** Choose a folder instead of a file. */
  directory?: boolean;
  onPick: (path: string) => void;
  onClose: () => void;
}

export default function WorkspaceFilePicker({ directory = false, onPick, onClose }: WorkspaceFilePickerProps) {
  const { t } = useTranslation();
  const cloudConfig = useAtomValue(cloudConfigAtom);
  const cloud = Boolean(getMcpRuntime() || cloudConfig?.editorMode);
  const [showHidden] = useSetting('bionodulo.showHiddenFiles');
  const [folder, setFolder] = useState('');
  const [entries, setEntries] = useState<Entry[]>([]);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  // The website listed fewer of the team's files than it holds.
  const [cut, setCut] = useState(false);
  const [filter, setFilter] = useState('');
  const filterRef = useRef<HTMLInputElement>(null);
  const request = useRef(0);

  const load = useCallback(async (path: string) => {
    const id = ++request.current;
    setLoading(true);
    setFailed(false);
    try {
      let next: Entry[];
      let shownFolder = path;
      let listCut = false;
      if (cloud) {
        // Only verified uploads can be a run's input; the Workspace panel lets
        // only those be dragged. The listing loads with the first cloud list.
        const { listCloudFiles } = await import('../../api/cloudFileList');
        const listing = await listCloudFiles();
        next = listing.files
          .filter(file => isUsableCloudUpload(file) && (!directory || /\.tar$/i.test(file.key)))
          .map(file => ({ name: file.name, path: file.key, type: 'file' as const }));
        listCut = listing.truncated;
      } else {
        const data = await apiGet<{ entries?: Entry[]; path?: string }>(`/workspace/files?path=${encodeURIComponent(path)}`);
        next = (data.entries ?? []).map(entry => ({ ...entry, path: workspaceRelativePath(entry.path) }));
        shownFolder = workspaceRelativePath(data.path ?? path);
      }
      if (id !== request.current) return;
      setEntries(sortEntries(next));
      setFolder(shownFolder);
      setCut(listCut);
    } catch (error) {
      if (id !== request.current) return;
      logError('workspace.picker.list', error);
      notifyCodeLoadFailure(error);
      setEntries([]);
      setCut(false);
      setFailed(true);
    }
    if (id === request.current) setLoading(false);
  }, [cloud, directory]);

  useEffect(() => {
    void load('');
    return () => { request.current += 1; };
  }, [load]);

  const open = (path: string) => {
    setFilter('');
    void load(path);
    filterRef.current?.focus();
  };

  const listed = useMemo(() => entries
    .filter(entry => showHidden || !entry.name.startsWith('.'))
    .map(entry => ({ entry, name: entry.name.toLowerCase() })), [entries, showHidden]);
  const rows = useMemo(() => {
    const needle = filter.trim().toLowerCase();
    return needle ? listed.filter(item => item.name.includes(needle)) : listed;
  }, [listed, filter]);
  const drawn = rows.length > PICKER_MAX_ROWS ? rows.slice(0, PICKER_MAX_ROWS) : rows;
  /** What to choose, and what to do where there is nothing to choose. */
  const cloudFolders = directory && cloud ? t('canvas.file.cloudFolder') : null;

  const footer = (
    <>
      <button type="button" className="bn-ui-button" onClick={onClose}>{t('common.cancel')}</button>
      {directory && !cloud && (
        <button type="button" className="bn-ui-button bn-ui-button-primary" onClick={() => onPick(folder || '.')}>
          {t('canvas.file.chooseFolder')}
        </button>
      )}
    </>
  );

  return (
    <Dialog
      title={directory ? t('canvas.file.pickFolderTitle') : t('canvas.file.pickFileTitle')}
      size="sm"
      className="file-picker"
      initialFocus={filterRef}
      onClose={onClose}
      footer={footer}
      header={(
        <div className="file-picker-bar">
          {!cloud && (
            <button type="button" className="file-picker-up" disabled={!folder || loading}
              aria-label={t('canvas.file.up')} title={t('canvas.file.up')} onClick={() => open(parentOf(folder))}>
              <Icon name="chevronLeft" size={14} />
            </button>
          )}
          <span className="file-picker-path">{cloud ? t('canvas.file.cloudUploads') : `/${folder}`}</span>
          <input
            ref={filterRef}
            type="search"
            className="file-picker-filter"
            value={filter}
            placeholder={t('canvas.file.filter')}
            aria-label={t('canvas.file.filter')}
            onChange={event => setFilter(event.target.value)}
          />
        </div>
      )}
    >
      {loading ? (
        <div className="file-picker-state">{t('common.loading')}</div>
      ) : failed ? (
        <div className="file-picker-state" role="alert">{t('canvas.file.listFailed')}</div>
      ) : rows.length === 0 ? (
        <div className="file-picker-state">{filter ? t('canvas.file.noMatch') : cloudFolders ?? t('canvas.file.empty')}</div>
      ) : (
        <>
          <ul className="file-picker-list" aria-label={t('canvas.file.listLabel')}>
            {drawn.map(({ entry }) => {
              const isFolder = entry.type === 'directory';
              return (
                <li key={entry.path}>
                  <button
                    type="button"
                    className="file-picker-row"
                    disabled={directory && !cloud && !isFolder}
                    onClick={() => (isFolder ? open(entry.path) : onPick(entry.path))}
                  >
                    <Icon name={isFolder ? 'folder' : 'file'} size={14} />
                    <span className="file-picker-name">{entry.name}</span>
                  </button>
                </li>
              );
            })}
          </ul>
          {cloudFolders && <div className="file-picker-state">{cloudFolders}</div>}
          {drawn.length < rows.length && (
            <div className="file-picker-state" role="status">
              {t('canvas.file.firstShown', { shown: drawn.length, count: rows.length })}
            </div>
          )}
        </>
      )}
      {!loading && cut && <div className="file-picker-state" role="status">{t('canvas.file.cloudListCut', { count: entries.length })}</div>}
    </Dialog>
  );
}
