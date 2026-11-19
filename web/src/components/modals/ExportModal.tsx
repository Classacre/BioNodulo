import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { Workflow } from '../../types';
import { saveToFile } from '../../utils';
import { embedWorkflowInPngDataUrl } from '../../utils/pngMetadata';
import { renderWorkflowThumbnailPng } from '../../utils/workflowThumbnail';
import { apiPost, ApiError } from '../../api/client';
import { logError } from '../../state/logging';
import Dialog from '../ui/Dialog';
import { Spinner } from '../ui/Spinner';

interface ExportModalProps {
  workflow: Workflow;
  /** The workflow was downloaded whole (as JSON, or inside the PNG), so the file can be imported again. */
  onExported?: (workflow: Workflow) => void;
  onClose: () => void;
}

type ExportFormat = 'png' | 'snakemake' | 'nextflow' | 'cwl' | 'galaxy' | 'references';
type ReferenceFormat = 'ris' | 'bibtex' | 'csv';

const FORMATS: { id: ExportFormat; labelKey: string; ext: string }[] = [
  { id: 'png', labelKey: 'exportModal.formats.png', ext: '.png' },
  { id: 'snakemake', labelKey: 'exportModal.formats.snakemake', ext: '.smk' },
  { id: 'nextflow', labelKey: 'exportModal.formats.nextflow', ext: '.nf' },
  { id: 'cwl', labelKey: 'exportModal.formats.cwl', ext: '.cwl-bundle.json' },
  { id: 'galaxy', labelKey: 'exportModal.formats.galaxy', ext: '.ga' },
  { id: 'references', labelKey: 'exportModal.formats.references', ext: '.ris' },
];

const REFERENCE_FORMATS: { id: ReferenceFormat; labelKey: string; ext: string; mime: string }[] = [
  { id: 'ris', labelKey: 'exportModal.references.formatRis', ext: '.ris', mime: 'application/x-research-info-systems' },
  { id: 'bibtex', labelKey: 'exportModal.references.formatBibtex', ext: '.bib', mime: 'application/x-bibtex' },
  { id: 'csv', labelKey: 'exportModal.references.formatCsv', ext: '.csv', mime: 'text/csv' },
];

function triggerDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function exportErrorMessage(error: unknown): string {
  if (error instanceof ApiError && error.body && typeof error.body === 'object') {
    const detail = (error.body as { detail?: unknown }).detail;
    if (typeof detail === 'string' && detail.trim()) return detail;
  }
  return error instanceof Error ? error.message : String(error);
}

export default function ExportModal({ workflow, onExported, onClose }: ExportModalProps) {
  const { t } = useTranslation();
  // PNG is now the default because (a) it carries the workflow in a tEXt
  // chunk so it doubles as both share image and importable artifact, and
  // (b) the user can always tick "JSON only" to fall back to a plain .json
  // payload without re-selecting the format. The JSON export lives inside
  // this tab — there is no separate JSON tab anymore.
  const [format, setFormat] = useState<ExportFormat>('png');
  const [referenceFormat, setReferenceFormat] = useState<ReferenceFormat>('ris');
  const [content, setContent] = useState('');
  const [generating, setGenerating] = useState(false);
  const [pngPreview, setPngPreview] = useState<string | null>(null);
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const generationRef = useRef(0);

  // PNG-specific options.
  const [transparentBg, setTransparentBg] = useState(false);
  const [pngQuality, setPngQuality] = useState(0.92);
  const [pngJsonOnly, setPngJsonOnly] = useState(false);

  const thumbnailRenderError = () => t('exportModal.thumbnailRenderFailed');

  const resetState = () => {
    generationRef.current += 1;
    setContent('');
    setPngPreview(null);
    setError(null);
    setGenerating(false);
  };

  const renderPng = () => renderWorkflowThumbnailPng(workflow, {
    transparent: transparentBg,
    quality: pngQuality,
  });

  const generate = async () => {
    const generation = ++generationRef.current;
    setGenerating(true);
    setError(null);
    try {
      if (format === 'png' && pngJsonOnly) {
        if (generation === generationRef.current) {
          setContent(JSON.stringify(workflow, null, 2));
          setPngPreview(null);
        }
      } else if (format === 'png') {
        const dataUrl = await renderPng();
        if (generation === generationRef.current) {
          setPngPreview(dataUrl);
          setContent('');
        }
      } else {
        const data = await apiPost<{ content?: string; workflow?: string }>(
          '/workflow/export',
          { workflow, format: format === 'references' ? referenceFormat : format },
        );
        if (generation === generationRef.current) {
          setContent(data.content || data.workflow || '');
          setPngPreview(null);
        }
      }
    } catch (err) {
      if (generation === generationRef.current) {
        logError('exportModal.generate', err);
        setError(format === 'png' && !pngJsonOnly ? thumbnailRenderError() : exportErrorMessage(err));
        setContent('');
        setPngPreview(null);
      }
    }
    if (generation === generationRef.current) setGenerating(false);
  };

  // Re-render the PNG preview when its options change AND a preview is
  // already on screen. We don't auto-trigger the very first render — the user
  // still clicks "Render thumbnail" once so we don't waste cycles on someone
  // who only opened the modal to grab JSON.
  useEffect(() => {
    if (format !== 'png' || pngJsonOnly || !pngPreview) return;
    let cancelled = false;
    (async () => {
      try {
        const dataUrl = await renderPng();
        if (!cancelled) setPngPreview(dataUrl);
      } catch {
        if (!cancelled) setError(thumbnailRenderError());
      }
    })();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [transparentBg, pngQuality]);

  const generatePngPreview = async () => {
    const generation = ++generationRef.current;
    setGenerating(true);
    try {
      const dataUrl = await renderPng();
      if (generation === generationRef.current) setPngPreview(dataUrl);
    } catch (err) {
      if (generation === generationRef.current) {
        logError('exportModal.generate', err);
        setError(thumbnailRenderError());
      }
    }
    if (generation === generationRef.current) setGenerating(false);
  };

  // The output pane always shows what Download would save in the new mode:
  // the JSON when "JSON only" is ticked, otherwise the rendered PNG (when
  // output was already on screen), never the other mode's leftovers.
  const changeJsonOnly = (jsonOnly: boolean) => {
    const hadOutput = Boolean(content || pngPreview);
    setPngJsonOnly(jsonOnly);
    resetState();
    if (jsonOnly) {
      setContent(JSON.stringify(workflow, null, 2));
    } else if (hadOutput) {
      void generatePngPreview();
    }
  };

  // References generate as soon as the tab opens or the sub-format changes —
  // the payload is tiny and users expect a ready-to-copy bibliography.
  useEffect(() => {
    if (format !== 'references') return;
    let cancelled = false;
    const generation = ++generationRef.current;
    (async () => {
      setGenerating(true);
      setError(null);
      try {
        const data = await apiPost<{ content?: string; workflow?: string }>(
          '/workflow/export',
          { workflow, format: referenceFormat },
        );
        if (!cancelled && generation === generationRef.current) {
          setContent(data.content || data.workflow || '');
          setPngPreview(null);
        }
      } catch (err) {
        if (!cancelled && generation === generationRef.current) {
          logError('exportModal.generate', err);
          setError(exportErrorMessage(err));
          setContent('');
        }
      } finally {
        if (!cancelled && generation === generationRef.current) setGenerating(false);
      }
    })();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [format, referenceFormat]);

  const downloadPng = async (baseName: string) => {
    setDownloading(true);
    setError(null);
    try {
      // Without a preview on screen, Download renders one first, so this tab
      // can only ever save an image.
      let preview = pngPreview;
      if (!preview) {
        try {
          preview = await renderPng();
          setPngPreview(preview);
          setContent('');
        } catch (err) {
          logError('exportModal.renderPng', err);
          setError(t('exportModal.pngRenderFailed'));
          return;
        }
      }
      try {
        triggerDownload(embedWorkflowInPngDataUrl(preview, workflow), `${baseName}.png`);
        onExported?.(workflow);
      } catch (err) {
        logError('exportModal.downloadPng', err);
        setError(t('exportModal.pngMetadataEmbedFailed'));
      }
    } finally {
      setDownloading(false);
    }
  };

  const download = () => {
    const baseName = workflow.name?.trim() || t('exportModal.defaultFilename');
    if (format === 'png') {
      if (pngJsonOnly) {
        saveToFile(JSON.stringify(workflow, null, 2), `${baseName}.json`, 'application/json');
        onExported?.(workflow);
      } else {
        void downloadPng(baseName);
      }
      return;
    }
    if (format === 'references') {
      const refFmt = REFERENCE_FORMATS.find(f => f.id === referenceFormat);
      saveToFile(content, `${baseName}${refFmt?.ext || '.txt'}`, refFmt?.mime || 'text/plain');
      return;
    }
    const ext = FORMATS.find(f => f.id === format)?.ext || '.txt';
    // Text never goes out under an image name.
    if (ext === '.png') return;
    saveToFile(content, `${baseName}${ext}`, format === 'cwl' ? 'application/json' : 'text/plain');
  };

  const downloadLabel = (label: string) => (downloading
    ? <><Spinner size="sm" label={t('exportModal.generating')} /> {t('exportModal.generating')}</>
    : label);

  const referencesEmpty = format === 'references' && !content && !generating && !error;

  return (
    <Dialog
      title={t('exportModal.title')}
      onClose={onClose}
      width={720}
      maxHeight="80vh"
      footer={<button className="btn" onClick={onClose}>{t('common.close')}</button>}
      hideCloseButton
    >
      <div style={{ display: 'flex', gap: 8, marginBottom: 12, flexWrap: 'wrap' }}>
        {FORMATS.map(f => (
          <button
            key={f.id}
            className={`env-type-tab ${format === f.id ? 'active' : ''}`}
            onClick={() => { setFormat(f.id); resetState(); }}
            type="button"
          >
            {t(f.labelKey)}
          </button>
        ))}
      </div>

      {format !== 'png' && format !== 'references' && (
        <div style={{ color: 'var(--muted)', fontSize: 12, marginBottom: 12 }}>
          {t(`exportModal.formatHelp.${format}`)}
        </div>
      )}

      {format === 'png' && (
        <div
          style={{
            background: 'var(--surface-2)',
            border: '1px solid var(--border)',
            borderRadius: 6,
            padding: 10,
            marginBottom: 12,
            display: 'flex',
            flexDirection: 'column',
            gap: 8,
          }}
        >
          <div style={{ fontSize: 11, color: 'var(--muted)' }}>
            {t('exportModal.pngHelp')}
          </div>
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12 }}>
            <input
              type="checkbox"
              checked={transparentBg}
              onChange={event => setTransparentBg(event.target.checked)}
              disabled={pngJsonOnly}
            />
            {t('exportModal.transparentBackground')}
          </label>
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12 }}>
            <span style={{ minWidth: 96 }}>{t('exportModal.resolution')}</span>
            <input
              type="range"
              min={0.5}
              max={1}
              step={0.05}
              value={pngQuality}
              onChange={event => setPngQuality(parseFloat(event.target.value))}
              disabled={pngJsonOnly}
              style={{ flex: 1 }}
            />
            <span style={{ width: 48, textAlign: 'right', fontVariantNumeric: 'tabular-nums', color: 'var(--muted)' }}>
              {Math.round(pngQuality * 100)}%
            </span>
          </label>
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12 }}>
            <input
              type="checkbox"
              checked={pngJsonOnly}
              onChange={event => changeJsonOnly(event.target.checked)}
            />
            {t('exportModal.jsonOnly')}
          </label>
        </div>
      )}

      {format === 'references' && (
        <div
          style={{
            background: 'var(--surface-2)',
            border: '1px solid var(--border)',
            borderRadius: 6,
            padding: 10,
            marginBottom: 12,
            display: 'flex',
            flexDirection: 'column',
            gap: 8,
          }}
        >
          <div style={{ fontSize: 11, color: 'var(--muted)' }}>
            {t('exportModal.references.description')}
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            {REFERENCE_FORMATS.map(f => (
              <button
                key={f.id}
                className={`env-type-tab ${referenceFormat === f.id ? 'active' : ''}`}
                onClick={() => {
                  setReferenceFormat(f.id);
                  resetState();
                }}
                type="button"
              >
                {t(f.labelKey)}
              </button>
            ))}
          </div>
        </div>
      )}

      {!content && !pngPreview && !referencesEmpty && (
        <div style={{ display: 'flex', gap: 8 }}>
          <button className="btn btn-primary" onClick={generate} disabled={generating || downloading}>
            {generating ? t('exportModal.generating') : format === 'png' && !pngJsonOnly ? t('exportModal.renderThumbnail') : t('exportModal.generate')}
          </button>
          {format === 'png' && !pngJsonOnly && !generating && (
            <button className="btn" onClick={download} disabled={downloading}>
              {downloadLabel(t('exportModal.downloadPng'))}
            </button>
          )}
        </div>
      )}

      {error && (
        <div style={{ color: 'var(--danger, #dc3545)', fontSize: 12, marginBottom: 8 }}>{error}</div>
      )}

      {referencesEmpty && (
        <div
          style={{
            border: '1px dashed var(--border)',
            borderRadius: 8,
            padding: 24,
            textAlign: 'center',
            color: 'var(--muted)',
            fontSize: 12,
          }}
        >
          {t('exportModal.references.empty')}
        </div>
      )}

      {pngPreview && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10, alignItems: 'flex-start' }}>
          <img
            src={pngPreview}
            alt={t('exportModal.thumbnailAlt')}
            style={{
              width: '100%',
              maxWidth: 640,
              borderRadius: 6,
              border: '1px solid var(--border)',
              // Checkerboard background reveals transparency at a glance.
              backgroundImage: transparentBg
                ? 'linear-gradient(45deg, rgba(127,127,127,0.18) 25%, transparent 25%), linear-gradient(-45deg, rgba(127,127,127,0.18) 25%, transparent 25%), linear-gradient(45deg, transparent 75%, rgba(127,127,127,0.18) 75%), linear-gradient(-45deg, transparent 75%, rgba(127,127,127,0.18) 75%)'
                : undefined,
              backgroundSize: transparentBg ? '16px 16px' : undefined,
              backgroundPosition: transparentBg ? '0 0, 0 8px, 8px -8px, -8px 0px' : undefined,
            }}
          />
          <div style={{ display: 'flex', gap: 8 }}>
            <button className="btn btn-primary" onClick={download} disabled={downloading || generating}>
              {downloadLabel(t('exportModal.downloadPng'))}
            </button>
            <button className="btn" onClick={generate} disabled={downloading}>{t('exportModal.regenerate')}</button>
          </div>
        </div>
      )}

      {content && (
        <>
          <textarea
            readOnly
            value={content}
            style={{ width: '100%', minHeight: 300, fontFamily: 'JetBrains Mono, monospace', fontSize: 11, padding: 12, border: '1px solid var(--border)', borderRadius: 8, background: 'var(--surface-2)', color: 'var(--text)', resize: 'vertical' }}
          />
          <div style={{ marginTop: 12, display: 'flex', gap: 8 }}>
            <button className="btn btn-primary" onClick={download} disabled={downloading || generating}>
              {downloadLabel(t('common.download'))}
            </button>
            <button className="btn" onClick={() => navigator.clipboard.writeText(content)}>{t('exportModal.copyToClipboard')}</button>
            <button className="btn" onClick={generate}>{t('exportModal.regenerate')}</button>
          </div>
        </>
      )}
    </Dialog>
  );
}
