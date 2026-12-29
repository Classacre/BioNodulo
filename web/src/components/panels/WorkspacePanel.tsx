import { useState, useEffect, useLayoutEffect, useCallback, useRef } from 'react';
import { useAtomValue, useSetAtom } from 'jotai';
import { formatBytes } from '../../utils/formatBytes';
import { WORKSPACE_FOLDER_DRAG } from '../canvas/FileParamControl';
import { useTranslation } from 'react-i18next';
import Icon from '../ui/Icon';
import { alertDialog } from '../ui';
import ContextMenu, { type MenuItem } from '../ui/ContextMenu';
import { apiGet, ApiError } from '../../api/client';
import { logError } from '../../state/logging';
import { useSetting } from '../../settings/store';
import { cloudAccountReadyAtom, cloudConfigAtom } from '../../state/appAtoms';
import { cloudPreviewSelectionAtom } from '../../state/cloudPreview';
import { htmlPreviewStateAtom, openLightboxAtom } from '../../state/lightboxAtoms';
import type { CloudFile } from '@bionodulo/contract';
import { listCloudFiles } from '../../api/cloudFileList';
import {
  finishUpload, StorageUnreachableError, uploadBrowserFileToCloud, uploadWorkspaceFileToCloud,
} from '../../api/cloudFiles';
import { cloudTrouble } from '../../features/cloudRuns/accountNotices';
import { useCloudFilesOwner } from '../../features/cloudRuns/cloudFilesOwner';
import { onFileSaved } from '../../features/fileEditor/savedFiles';
import { downloadCloudFile as handOut } from '../../features/cloudRuns/readCloudFile';
import { getMcpRuntime } from '../../mcp/runtime';
import { appPath } from '../../utils/appBase';
import { previewKindForPath } from '../../utils/nodePreview';
import { isUsableCloudUpload, workspaceRelativePath } from '../../utils/workspacePaths';
import '../../i18n/locales/en-surfaces/accountNotices';
import '../../i18n/locales/en-surfaces/workspace';

interface FileEntry {
  name: string;
  path: string;
  type: 'file' | 'directory';
  size?: number;
}
interface WorkspacePanelProps {
  onClose: () => void;
  onOpenSettings?: () => void;
  onImportWorkflow?: (wf: any) => void;
}

const isWorkflowFile = (name: string) => name.endsWith('.json');

const TROUBLE_TEXT = {
  noAnswer: 'accountNotices.noAnswer', refused: 'accountNotices.refused', noTeam: 'accountNotices.noTeam',
} as const;

export default function WorkspacePanel(props: WorkspacePanelProps) {
  const { owner, allowed } = useCloudFilesOwner();
  // A new owner gets a fresh component before paint. Old async closures retain
  // their unmounted instance's invalidated liveness guard, even after A -> B -> A.
  return <ScopedWorkspacePanel key={owner} {...props} cloudOwner={owner} cloudAllowed={allowed} />;
}

function ScopedWorkspacePanel({ onClose, onOpenSettings, onImportWorkflow, cloudOwner, cloudAllowed }: WorkspacePanelProps & { cloudOwner: string; cloudAllowed: boolean }) {
  const { t, i18n } = useTranslation();
  const [showHidden] = useSetting('bionodulo.showHiddenFiles');
  const [path, setPath] = useState('');
  const [files, setFiles] = useState<FileEntry[]>([]);
  const [filesError, setFilesError] = useState('');
  // Hide dotfiles unless the user opts in (bionodulo.showHiddenFiles).
  const visibleFiles = showHidden ? files : files.filter(f => !f.name.startsWith('.'));
  /** How the files of this folder can be saved after an edit, as the engine says it. */
  const [saving, setSaving] = useState<'here' | 'copy' | 'no'>('no');
  const [loading, setLoading] = useState(false);
  const [rootPath, setRootPath] = useState('');
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const openWindow = useSetAtom(htmlPreviewStateAtom);
  const openLightbox = useSetAtom(openLightboxAtom);
  const openCloudWindow = useSetAtom(cloudPreviewSelectionAtom);
  const fileListRef = useRef<HTMLDivElement>(null);
  const lastSelectedRef = useRef<string | null>(null);

  // Cloud tab: only offered when signed into a BioNodulo account.
  const cloudConfig = useAtomValue(cloudConfigAtom);
  const accountReady = useAtomValue(cloudAccountReadyAtom);
  const runtime = getMcpRuntime();
  const cloudOnly = Boolean(runtime || cloudConfig?.editorMode);
  const cloudAvailable = cloudOnly || accountReady;
  // A chat hands this page no bytes of a file, so there a file can only be downloaded.
  const opensCloudFiles = !runtime;
  const [tab, setTab] = useState<'local' | 'cloud'>(() => cloudOnly ? 'cloud' : 'local');
  const [cloudFiles, setCloudFiles] = useState<CloudFile[]>([]);
  const [cloudLoading, setCloudLoading] = useState(false);
  const [cloudError, setCloudError] = useState('');
  const [listFailed, setListFailed] = useState(false);
  // The website listed fewer files than the team holds.
  const [listCut, setListCut] = useState(false);
  const [uploading, setUploading] = useState(false);
  const uploadInputRef = useRef<HTMLInputElement>(null);
  // Right-click menu over a local or cloud file row.
  const [menu, setMenu] = useState<{ x: number; y: number; items: MenuItem[] } | null>(null);
  const alive = useRef(true);
  const listGeneration = useRef(0);
  useLayoutEffect(() => {
    alive.current = true;
    return () => { alive.current = false; listGeneration.current += 1; };
  }, []);

  const loadCloudFiles = useCallback(async () => {
    if (!alive.current || !cloudAllowed) return;
    const generation = ++listGeneration.current;
    setCloudLoading(true); setCloudError(''); setListCut(false); setListFailed(false);
    try {
      const listing = await listCloudFiles();
      if (!alive.current || generation !== listGeneration.current) return;
      setCloudFiles(listing.files);
      setListCut(listing.truncated);
    } catch (err) {
      if (!alive.current || generation !== listGeneration.current) return;
      logError('workspace.cloud.list', err);
      setCloudError(runtime
        ? t('workspace.cloudListErrorHost')
        : cloudOnly ? t('workspace.cloudListError') : t(TROUBLE_TEXT[cloudTrouble(err)]));
      setCloudFiles([]);
      setListFailed(true);
    }
    if (alive.current && generation === listGeneration.current) setCloudLoading(false);
  }, [t, runtime, cloudOnly, cloudAllowed]);

  useEffect(() => {
    if (tab === 'cloud' && cloudAvailable) loadCloudFiles();
  }, [tab, cloudAvailable, loadCloudFiles]);
  // Fall back to local if the account signs out while on the cloud tab.
  useEffect(() => {
    if (cloudOnly) setTab('cloud');
    else if (!cloudAvailable && tab === 'cloud') setTab('local');
  }, [cloudOnly, cloudAvailable, tab]);

  const uploadSelectedFiles = useCallback(async (files: FileList | null) => {
    if (!files?.length || !alive.current || !cloudAllowed) return;
    setUploading(true);
    setCloudError('');
    try {
      for (const file of Array.from(files)) {
        if (!alive.current) return;
        await uploadBrowserFileToCloud(file);
      }
      if (!alive.current) return;
      await loadCloudFiles();
    } catch (err) {
      if (!alive.current) return;
      logError('workspace.cloud.upload', err);
      setCloudError(!cloudOnly && err instanceof StorageUnreachableError ? t('workspace.uploadBlocked')
        : !cloudOnly && err instanceof TypeError ? t('accountNotices.noAnswer')
          : err instanceof Error ? err.message : t('workspace.uploadError'));
    } finally {
      if (alive.current) {
        setUploading(false);
        if (uploadInputRef.current) uploadInputRef.current.value = '';
      }
    }
  }, [t, loadCloudFiles, cloudOnly, cloudAllowed]);

  const downloadCloudFile = useCallback(async (file: CloudFile) => {
    if (!alive.current || !cloudAllowed) return;
    try {
      await handOut(file, cloudOnly);
    } catch (err) {
      if (!alive.current) return;
      logError('workspace.cloud.download', err);
      setCloudError(err instanceof Error ? err.message : t('workspace.downloadError'));
    }
  }, [t, cloudOnly, cloudAllowed]);

  const openCloudFile = useCallback((file: CloudFile) => {
    if (alive.current && cloudAllowed) openCloudWindow({ file, scope: cloudOwner });
  }, [cloudAllowed, cloudOwner, openCloudWindow]);

  const verifyPendingUpload = useCallback(async (file: CloudFile) => {
    if (!alive.current || !cloudAllowed) return;
    setCloudError('');
    try {
      await finishUpload(file.key);
      if (alive.current) await loadCloudFiles();
    } catch (err) {
      if (!alive.current) return;
      logError('workspace.cloud.verify', err);
      setCloudError(err instanceof Error ? err.message : t('workspace.verifyError'));
    }
  }, [t, loadCloudFiles, cloudAllowed]);

  // Read a local workspace file's raw bytes and upload it to cloud storage.
  const sendToCloud = useCallback(async (file: FileEntry) => {
    if (!alive.current || !cloudAllowed) return;
    try {
      await uploadWorkspaceFileToCloud(file.path, file.name);
      if (alive.current && tab === 'cloud') loadCloudFiles();
    } catch (err) {
      if (!alive.current) return;
      logError('workspace.sendToCloud', err);
      await alertDialog(t('workspace.sendToCloudError'));
    }
  }, [t, tab, loadCloudFiles, cloudAllowed]);

  /** A picture in the lightbox, any other file in the window that shows files. */
  const openLocalFile = useCallback((file: FileEntry) => {
    const src = appPath(`/api/workspace/download?path=${encodeURIComponent(file.path)}`);
    if (previewKindForPath(file.name) === 'image') {
      openLightbox({ images: [{ src, alt: file.name, filename: file.name }], index: 0 });
      return;
    }
    const importText = (text: string) => {
      let workflow: unknown;
      try { workflow = JSON.parse(text); } catch { return false; }
      onImportWorkflow!(workflow);
      return true;
    };
    openWindow({ src, filename: file.name, path: file.path, own: {
      ...(onImportWorkflow && isWorkflowFile(file.name) && { onImport: importText }), ...(saving !== 'no' && { saving }),
    } });
  }, [openLightbox, openWindow, onImportWorkflow, saving]);

  const openLocalMenu = useCallback((e: React.MouseEvent, file: FileEntry) => {
    if (file.type !== 'file' || !alive.current) return;
    e.preventDefault();
    setMenu({ x: e.clientX, y: e.clientY, items: [
      { key: 'open', label: t('workspace.open'), icon: 'eye', onClick: () => openLocalFile(file) },
      ...(cloudAvailable && cloudAllowed ? [{ key: 'send', label: t('workspace.sendToCloud'), icon: 'export', onClick: () => { void sendToCloud(file); } }] : []),
    ] });
  }, [cloudAvailable, cloudAllowed, t, sendToCloud, openLocalFile]);

  const openCloudMenu = useCallback((e: React.MouseEvent, file: CloudFile) => {
    if (!alive.current || !cloudAllowed) return;
    e.preventDefault();
    setMenu({ x: e.clientX, y: e.clientY, items: file.verificationPending ? [
      { key: 'verify', label: t('workspace.verifyUpload'), icon: 'activity', onClick: () => { void verifyPendingUpload(file); } },
    ] : [
      ...(opensCloudFiles ? [{ key: 'open', label: t('workspace.open'), icon: 'eye', onClick: () => openCloudFile(file) }] : []),
      { key: 'download', label: t('workspace.download'), icon: 'download', onClick: () => { void downloadCloudFile(file); } },
    ] });
  }, [t, opensCloudFiles, openCloudFile, downloadCloudFile, verifyPendingUpload, cloudAllowed]);

  const loadRoot = useCallback(async () => {
    try {
      const data = await apiGet<{ root?: string }>('/workspace/root');
      if (data.root) setRootPath(data.root);
    } catch (err) {
      logError('workspace.root.load', err);
    }
  }, []);

  const loadFiles = useCallback(async (p: string) => {
    const relativePath = workspaceRelativePath(p);
    setLoading(true);
    setFilesError('');
    setPath(relativePath);
    setSelected(new Set());
    lastSelectedRef.current = null;
    try {
      const data = await apiGet<{ entries?: FileEntry[]; path?: string; saving?: 'here' | 'copy' | 'no' }>(`/workspace/files?path=${encodeURIComponent(relativePath)}`);
      setFiles((data.entries || []).map(file => ({ ...file, path: workspaceRelativePath(file.path) })));
      setPath(workspaceRelativePath(data.path ?? relativePath));
      setSaving(data.saving ?? 'no');
    } catch (err) {
      logError('workspace.files.load', err);
      setFiles([]);
      const message = t('workspace.listError');
      const detail = err instanceof ApiError ? (err.body as { detail?: unknown } | null)?.detail : undefined;
      setFilesError(typeof detail === 'string' && detail.trim() ? `${message} ${detail.trim()}` : message);
    }
    setLoading(false);
  }, [t]);

  useEffect(() => {
    if (cloudOnly) return;
    loadRoot();
    loadFiles('');
  }, [cloudOnly, loadRoot, loadFiles]);

  // The file window saved a file, perhaps as a new one of this folder.
  useEffect(() => onFileSaved(where => {
    if (where === 'cloud') { if (tab === 'cloud') void loadCloudFiles(); } else if (!cloudOnly) void loadFiles(path);
  }), [tab, cloudOnly, path, loadCloudFiles, loadFiles]);

  const handleRefresh = async () => {
    await loadRoot();
    loadFiles(path);
  };

  const handleSelect = (e: React.MouseEvent, file: FileEntry) => {
    const isCtrl = e.ctrlKey || e.metaKey;
    const isShift = e.shiftKey;

    if (isShift && lastSelectedRef.current && fileListRef.current) {
      // Range select
      const names = visibleFiles.map(f => f.path);
      const lastIdx = names.indexOf(lastSelectedRef.current);
      const currIdx = names.indexOf(file.path);
      const [start, end] = lastIdx < currIdx ? [lastIdx, currIdx] : [currIdx, lastIdx];
      const range = visibleFiles.slice(start, end + 1).map(f => f.path);
      setSelected(prev => {
        const next = new Set(prev);
        range.forEach(p => next.add(p));
        return next;
      });
      lastSelectedRef.current = file.path;
      return;
    }

    if (isCtrl) {
      setSelected(prev => {
        const next = new Set(prev);
        if (next.has(file.path)) next.delete(file.path);
        else next.add(file.path);
        return next;
      });
      lastSelectedRef.current = file.path;
      return;
    }

    setSelected(new Set([file.path]));
    lastSelectedRef.current = file.path;
  };

  const handleDoubleClick = (file: FileEntry) => {
    if (file.type === 'directory') void loadFiles(file.path);
    else openLocalFile(file);
  };

  const handleDragStart = (e: React.DragEvent, file: FileEntry) => {
    e.dataTransfer.effectAllowed = 'copy';
    if (file.type === 'directory') {
      // Only a folder field of a step takes it. No plain text: any text field would take that.
      e.dataTransfer.setData(WORKSPACE_FOLDER_DRAG, file.path);
      return;
    }
    if (file.name.endsWith('.json')) {
      // Workflow JSON: prefer workflow-import semantics when dropped on canvas.
      e.dataTransfer.setData('application/bionodulo-workflow-path', file.path);
    }
    // Always set the generic workspace-file mime so non-workflow files (FASTQ,
    // FASTA, ...) can be dropped onto the canvas to spawn an input_file node.
    e.dataTransfer.setData('application/bionodulo-workspace-file', file.path);
    e.dataTransfer.setData('text/plain', file.path);
  };

  const parentPath = (p: string) => {
    if (p === '') return null;
    const parts = workspaceRelativePath(p).split('/').filter(Boolean);
    parts.pop();
    return parts.join('/');
  };

  const fileTitle = (file: FileEntry) => {
    if (file.type === 'directory') return t('workspace.directoryOpenTitle');
    if (isWorkflowFile(file.name)) return t('workspace.workflowFileTitle');
    return t('workspace.inputFileTitle');
  };

  const formatFileSize = (bytes: number) => formatBytes(bytes, t, i18n.language);

  return (
    <div className="rail-panel">
      <div className="rail-panel-header">
        <span>{t('workspace.title')}</span>
        <button className="btn btn-icon btn-sm" onClick={onClose} title={t('common.close')} aria-label={t('common.close')}>✕</button>
      </div>

      <div className="rail-panel-body">
        {cloudAvailable && !cloudOnly && (
          <div className="workspace-tabs" role="tablist">
            <button role="tab" aria-selected={tab === 'local'} className={`workspace-tab ${tab === 'local' ? 'active' : ''}`} onClick={() => setTab('local')}>
              <Icon name="folder" size={13} /> {t('workspace.tabLocal')}
            </button>
            <button role="tab" aria-selected={tab === 'cloud'} className={`workspace-tab ${tab === 'cloud' ? 'active' : ''}`} onClick={() => setTab('cloud')}>
              <Icon name="server" size={13} /> {t('workspace.tabCloud')}
            </button>
          </div>
        )}

        {tab === 'cloud' && cloudAvailable ? (
          <div className="workspace-cloud">
            <div className="workspace-cloud-toolbar">
              <span className="workspace-cloud-hint">{t(opensCloudFiles ? 'workspace.cloudHint' : 'workspace.cloudHintHost')}</span>
              <input ref={uploadInputRef} type="file" multiple style={{ display: 'none' }} aria-label={t('workspace.chooseCloudFiles')} onChange={e => { void uploadSelectedFiles(e.target.files); }} />
              <button className="btn btn-sm" disabled={uploading || !cloudAllowed} onClick={() => uploadInputRef.current?.click()}>{t(uploading ? 'workspace.uploading' : 'workspace.upload')}</button>
              <button className="btn btn-icon btn-sm" onClick={loadCloudFiles} title={t('common.refresh')}><Icon name="activity" size={13} /></button>
            </div>
            {cloudError && <div className="workspace-root-error">{cloudError}</div>}
            {!cloudLoading && listCut && (
              <div className="workspace-cloud-cut" role="status">{t('workspace.cloudListCut', { count: cloudFiles.length })}</div>
            )}
            {cloudLoading ? (
              <div className="workspace-loading">{t('common.loading')}</div>
            ) : cloudFiles.length === 0 ? (
              // Without an answer nothing is known about the files, least of all that there are none.
              listFailed && !cloudOnly ? null : <div className="workspace-empty">{t('workspace.cloudEmpty')}</div>
            ) : (
              <div className="workspace-file-list">
                {cloudFiles.map(f => (
                  <div
                    key={f.key}
                    className="workspace-file-row"
                    onContextMenu={(e) => openCloudMenu(e, f)}
                    onDoubleClick={() => { if (f.verificationPending) void verifyPendingUpload(f); else if (opensCloudFiles) openCloudFile(f); else void downloadCloudFile(f); }}
                    draggable={isUsableCloudUpload(f)}
                    onDragStart={e => {
                      if (!alive.current || !cloudAllowed || !isUsableCloudUpload(f)) return;
                      e.dataTransfer.setData('application/bionodulo-workspace-file', f.key);
                      e.dataTransfer.setData('text/plain', f.key);
                      e.dataTransfer.effectAllowed = 'copy';
                    }}
                    title={t(f.verificationPending ? 'workspace.cloudPendingTitle'
                      : isUsableCloudUpload(f) ? (opensCloudFiles ? 'workspace.cloudInputTitle' : 'workspace.cloudInputTitleHost')
                        : opensCloudFiles ? 'workspace.openTitle' : 'workspace.download')}
                  >
                    <span className="workspace-file-icon">☁️</span>
                    <span className="workspace-file-name">{f.name}</span>
                    <span className="workspace-file-size">{formatFileSize(f.size)}</span>
                    {f.verificationPending && <span className="workspace-file-size">{t('workspace.pendingVerification')}</span>}
                  </div>
                ))}
              </div>
            )}
          </div>
        ) : (
        <>
        {/* Root controls */}
        <div className="workspace-root-controls">
          <div className="workspace-root-label">{t('workspace.rootLabel')}</div>
          <div className="workspace-root-row">
            <span className="workspace-root-path" title={rootPath}>{rootPath}</span>
            <button className="btn btn-icon btn-sm" onClick={handleRefresh} title={t('common.refresh')} aria-label={t('common.refresh')}>
              <Icon name="activity" size={13} />
            </button>
            {onOpenSettings && (
              <button className="btn btn-icon btn-sm" onClick={onOpenSettings} title={t('workspace.openSettings')}>
                <Icon name="settings" size={14} />
              </button>
            )}
          </div>
        </div>

        <hr className="workspace-separator" />

        {/* Breadcrumb */}
        <div className="workspace-breadcrumb">
          {parentPath(path) !== null && (
            <button
              type="button"
              className="btn btn-sm workspace-breadcrumb-parent"
              onClick={() => { const pp = parentPath(path); if (pp !== null) loadFiles(pp); }}
              title={t('workspace.goUp')}
              aria-label={t('workspace.goUp')}
            >
              <Icon name="chevronUp" size={12} /> ..
            </button>
          )}
          <span className="workspace-breadcrumb-path">{path || '/'}</span>
          {selected.size > 0 && (
            <span className="workspace-selection-count">{t('workspace.selectedCount', { count: selected.size })}</span>
          )}
        </div>

        {/* File list */}
        {loading ? (
          <div className="workspace-loading">{t('common.loading')}</div>
        ) : filesError ? (
          <div className="workspace-root-error" role="alert">
            {filesError}
            <button className="btn btn-sm" onClick={() => loadFiles(path)}>
              {t('common.retry')}
            </button>
          </div>
        ) : (
          <div className="workspace-file-list" ref={fileListRef}>
            {visibleFiles.length === 0 && (
              <div className="workspace-empty">{t('workspace.emptyDirectory')}</div>
            )}
            {visibleFiles.map(file => {
              const isSelected = selected.has(file.path);
              return (
                <div
                  key={file.path}
                  className={`workspace-file-row ${isSelected ? 'selected' : ''}`}
                  onClick={(e) => handleSelect(e, file)}
                  onDoubleClick={() => handleDoubleClick(file)}
                  onContextMenu={(e) => openLocalMenu(e, file)}
                  draggable
                  onDragStart={(e) => handleDragStart(e, file)}
                  title={fileTitle(file)}
                >
                  <input
                    type="checkbox"
                    className="workspace-file-checkbox"
                    checked={isSelected}
                    onChange={() => {}}
                    onClick={e => e.stopPropagation()}
                  />
                  <span className="workspace-file-icon">
                    {file.type === 'directory' ? '📁' : isWorkflowFile(file.name) ? '🔷' : '📄'}
                  </span>
                  <span className="workspace-file-name">{file.name}</span>
                  {file.size !== undefined && file.type === 'file' && (
                    <span className="workspace-file-size">{formatFileSize(file.size)}</span>
                  )}
                </div>
              );
            })}
          </div>
        )}
        </>
        )}
      </div>

      {menu && <ContextMenu x={menu.x} y={menu.y} items={menu.items} onClose={() => setMenu(null)} />}
    </div>
  );
}
