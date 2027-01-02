import '../../styles/ux/export.css';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { ObjectInfo, Workflow } from '../../types';
import {
  DEFAULT_EXPORT_OPTIONS, downloadExport, EXPORT_SPECS, exportSpec,
  type ExportFormatId, type ExportOptions, type ReferenceFormat,
} from '../../features/export/exportSpecs';
import { useExportPreview } from '../../features/export/useExportPreview';
import { logError } from '../../state/logging';
import Dialog from '../ui/Dialog';
import { Spinner } from '../ui/Spinner';
import '../../i18n/locales/en-surfaces/exportModal';

interface ExportModalProps {
  workflow: Workflow;
  /** The node catalogue: the picture names and sizes the nodes as the canvas does, and passwords are left out by it. */
  objectInfo?: ObjectInfo;
  /** The workflow was downloaded whole (as JSON, or inside the PNG), so the file can be imported again. */
  onExported?: (workflow: Workflow) => void;
  onClose: () => void;
}

const REFERENCE_FORMATS: { id: ReferenceFormat; labelKey: string }[] = [
  { id: 'ris', labelKey: 'exportModal.references.formatRis' },
  { id: 'bibtex', labelKey: 'exportModal.references.formatBibtex' },
  { id: 'csv', labelKey: 'exportModal.references.formatCsv' },
];

/**
 * One tab per format. A format's content is made when its tab opens, shown
 * inside the dialog, and saved by the one primary button, named after the
 * file it downloads.
 */
export default function ExportModal({ workflow, objectInfo, onExported, onClose }: ExportModalProps) {
  const { t } = useTranslation();
  const [format, setFormat] = useState<ExportFormatId>('image');
  const [options, setOptions] = useState<ExportOptions>(DEFAULT_EXPORT_OPTIONS);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const spec = exportSpec(format);
  const preview = useExportPreview(spec, workflow, options, { objectInfo });
  const { content, generating } = preview;
  // Read from the picture shown, which is the file Download saves.
  const [pictureSize, setPictureSize] = useState<{ width: number; height: number } | null>(null);
  const showsPicture = content?.kind === 'image';
  useEffect(() => {
    if (!showsPicture) setPictureSize(null);
  }, [showsPicture]);
  const error = downloadError ?? preview.error;
  const extension = spec.extension(options);
  const setOption = <K extends keyof ExportOptions>(key: K, value: ExportOptions[K]) => {
    setDownloadError(null);
    setOptions(previous => ({ ...previous, [key]: value }));
  };

  const download = () => {
    if (!content || generating) return;
    setDownloadError(null);
    try {
      downloadExport(spec, content, workflow, options, objectInfo ?? {});
      if (spec.wholeWorkflow) onExported?.(workflow);
    } catch (err) {
      logError('exportModal.downloadPng', err);
      setDownloadError(t('exportModal.pngMetadataEmbedFailed'));
    }
  };

  const files = content?.kind === 'files' ? content.files : null;
  const [shownPath, setShownPath] = useState('');
  // The file to start from, until another is chosen; the other formats have files of other names.
  const shownFile = files?.find(file => file.path === shownPath) ?? files?.[0];
  const text = content?.kind === 'text' ? content.text : shownFile?.text ?? null;
  const referencesEmpty = format === 'references' && text === '' && !generating;
  const canDownload = Boolean(content) && !generating && !referencesEmpty;
  // With nothing to show but a refusal or a notice, the panel has no use for its resize grip.
  const still = referencesEmpty || (Boolean(error) && !content);

  return (
    <Dialog
      title={t('exportModal.title')}
      onClose={onClose}
      width={720}
      maxHeight="80vh"
      className="export-dialog"
      hideCloseButton
      footer={(
        <>
          {text ? (
            <button className="btn export-copy" type="button" onClick={() => { void navigator.clipboard.writeText(text); }}>
              {t('exportModal.copyToClipboard')}
            </button>
          ) : null}
          <button className="btn" type="button" onClick={onClose}>{t('common.close')}</button>
          <button className="btn btn-primary" type="button" onClick={download} disabled={!canDownload}>
            {t('exportModal.download', { extension })}
          </button>
        </>
      )}
    >
      <div className="export-formats" role="tablist" aria-label={t('exportModal.formatsLabel')}>
        {EXPORT_SPECS.map(candidate => (
          <button
            key={candidate.id}
            id={`export-format-${candidate.id}`}
            className={`export-format${candidate.id === format ? ' active' : ''}`}
            role="tab"
            type="button"
            aria-selected={candidate.id === format}
            aria-controls="export-format-panel"
            onClick={() => { setDownloadError(null); setFormat(candidate.id); }}
          >
            {t(candidate.labelKey)}
          </button>
        ))}
      </div>

      <div id="export-format-panel" className={`export-panel${still ? ' export-panel-still' : ''}`} role="tabpanel" aria-labelledby={`export-format-${format}`}>
        {spec.helpKey && <p className="export-help">{t(spec.helpKey)}</p>}

        {format === 'image' && (
          <div className="export-options">
            <label className="export-option">
              <input
                type="checkbox"
                checked={options.transparent}
                onChange={event => setOption('transparent', event.target.checked)}
              />
              {t('exportModal.transparentBackground')}
            </label>
            <label className="export-option">
              <span className="export-option-name">{t('exportModal.resolution')}</span>
              <input
                id="export-resolution"
                type="range"
                min={0.5}
                max={1}
                step={0.05}
                value={options.quality}
                onChange={event => setOption('quality', parseFloat(event.target.value))}
              />
              <span className="export-option-value">{Math.round(options.quality * 100)}%</span>
            </label>
            {/* Here also while it is empty: a live region is announced when its text changes, not when it appears. */}
            <output className="export-option export-option-value" htmlFor="export-resolution">
              {showsPicture && pictureSize ? t('exportModal.pictureSize', pictureSize) : null}
            </output>
          </div>
        )}

        {format === 'references' && (
          <div className="export-options" role="radiogroup" aria-label={t('exportModal.references.formatLabel')}>
            {REFERENCE_FORMATS.map(reference => (
              <label key={reference.id} className="export-option">
                <input
                  type="radio"
                  name="export-reference-format"
                  checked={options.references === reference.id}
                  onChange={() => setOption('references', reference.id)}
                />
                {t(reference.labelKey)}
              </label>
            ))}
          </div>
        )}

        {error && (content
          ? <div className="export-error" role="alert">{error}</div>
          : <div className="export-placeholder export-placeholder-error" role="alert">{error}</div>)}

        {!error && !content && generating && (
          <div className="export-placeholder">
            <Spinner size="sm" label={t('exportModal.generating')} /> {t('exportModal.generating')}
          </div>
        )}

        {referencesEmpty && <div className="export-placeholder">{t('exportModal.references.empty')}</div>}

        {content?.kind === 'image' && (
          <div className="export-image-frame">
            <img
              className={`export-image${options.transparent ? ' transparent' : ''}`}
              src={content.dataUrl}
              alt={t('exportModal.thumbnailAlt')}
              onLoad={({ currentTarget }) => setPictureSize({ width: currentTarget.naturalWidth, height: currentTarget.naturalHeight })}
            />
          </div>
        )}

        {files && shownFile && (
          <label className="export-option export-files">
            <span className="export-option-name">{t('exportModal.fileInZip')}</span>
            <select className="select-input" value={shownFile.path} onChange={event => setShownPath(event.target.value)}>
              {files.map(file => <option key={file.path} value={file.path}>{file.path}</option>)}
            </select>
          </label>
        )}

        {text ? (
          <textarea
            className="export-text"
            readOnly
            value={text}
            aria-label={shownFile ? t('exportModal.fileContentLabel', { path: shownFile.path }) : t('exportModal.contentLabel', { extension })}
          />
        ) : null}
      </div>
    </Dialog>
  );
}
