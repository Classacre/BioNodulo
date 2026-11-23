// Choose a file (or a folder) for a parameter from the workspace: the same
// listing the Workspace panel shows (GET /workspace/files?path=), a filter
// box, folders opened by a click and a file chosen by a click, which hands
// back its workspace-relative path. In the cloud editor, which has no local
// workspace, it lists the uploaded files instead and hands back their key.
import '../../styles/ux/node-body.css';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import { apiGet } from '../../api/client';
import { listCloudFiles } from '../../api/website';
import { getMcpRuntime } from '../../mcp/runtime';
import { useSetting } from '../../settings/store';
import { cloudConfigAtom } from '../../state/appAtoms';
import { logError } from '../../state/logging';
import Dialog from '../ui/Dialog';
import Icon from '../ui/Icon';

interface Entry {
  name: string;
  path: string;
  type: 'file' | 'directory';
}

// The workspace answers with paths relative to its root in the host's
// separators; an empty path is the root itself.
function relativePath(path: string): string {
  const normalized = path.replace(/\\/g, '/');
  return normalized === '.' ? '' : normalized;
}

function parentOf(path: string): string {
  const cut = path.lastIndexOf('/');
  return cut < 0 ? '' : path.slice(0, cut);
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
      if (cloud) {
        // Only uploaded files can be a run's input.
        next = (await listCloudFiles())
          .filter(file => file.key.startsWith('uploads/'))
          .map(file => ({ name: file.name, path: file.key, type: 'file' as const }));
      } else {
        const data = await apiGet<{ entries?: Entry[]; path?: string }>(`/workspace/files?path=${encodeURIComponent(path)}`);
        next = (data.entries ?? []).map(entry => ({ ...entry, path: relativePath(entry.path) }));
        shownFolder = relativePath(data.path ?? path);
      }
      if (id !== request.current) return;
      setEntries(next);
      setFolder(shownFolder);
    } catch (error) {
      if (id !== request.current) return;
      logError('workspace.picker.list', error);
      setEntries([]);
      setFailed(true);
    }
    if (id === request.current) setLoading(false);
  }, [cloud]);

  useEffect(() => {
    void load('');
    return () => { request.current += 1; };
  }, [load]);

  const open = (path: string) => {
    setFilter('');
    void load(path);
    filterRef.current?.focus();
  };

  const rows = useMemo(() => {
    const needle = filter.trim().toLowerCase();
    return entries
      .filter(entry => showHidden || !entry.name.startsWith('.'))
      .filter(entry => !needle || entry.name.toLowerCase().includes(needle))
      .sort((a, b) => (a.type === b.type ? a.name.localeCompare(b.name) : a.type === 'directory' ? -1 : 1));
  }, [entries, filter, showHidden]);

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
        <div className="file-picker-state">{filter ? t('canvas.file.noMatch') : t('canvas.file.empty')}</div>
      ) : (
        <ul className="file-picker-list" aria-label={t('canvas.file.listLabel')}>
          {rows.map(entry => {
            const isFolder = entry.type === 'directory';
            return (
              <li key={entry.path}>
                <button
                  type="button"
                  className="file-picker-row"
                  disabled={directory && !isFolder}
                  onClick={() => (isFolder ? open(entry.path) : onPick(entry.path))}
                >
                  <Icon name={isFolder ? 'folder' : 'file'} size={14} />
                  <span className="file-picker-name">{entry.name}</span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </Dialog>
  );
}
