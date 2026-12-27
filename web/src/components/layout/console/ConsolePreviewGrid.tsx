import { useSetAtom } from 'jotai';
import type { TFunction } from 'i18next';
import Icon from '../../ui/Icon';
import { htmlPreviewStateAtom, openLightboxAtom } from '../../../state/lightboxAtoms';
import { previewUrl } from '../../../utils/nodePreview';
import type { RunRecord } from '../../../types';
import { openInWindow } from './openInWindow';
import '../../../i18n/locales/en-surfaces/console';

const IMAGE_EXTS = ['.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp', '.bmp'];
const HTML_EXTS = ['.html', '.htm'];

interface ImagePreview { src: string; alt: string; filename: string; runId: string; nodeId: string }
interface HtmlPreview { src: string; filename: string; runId: string; nodeId: string }

export interface ConsolePreviews {
  images: ImagePreview[];
  html: HtmlPreview[];
}

function hasExtension(path: string, extensions: string[]): boolean {
  const lower = path.toLowerCase();
  return extensions.some(ext => lower.endsWith(ext));
}

/** The file's name; the engine writes its paths as its system does, on Windows with backslashes. */
function fileName(path: string): string | undefined {
  return path.split(/[\\/]/).pop();
}

/** Image and HTML outputs of local runs, served by the host from the run directory. */
export function derivePreviews(history: RunRecord[], t: TFunction): ConsolePreviews {
  const images: ImagePreview[] = [];
  const html: HtmlPreview[] = [];
  for (const run of history) {
    for (const [nodeId, path] of Object.entries(run.previews || {})) {
      const src = previewUrl({ runId: run.run_id, nodeId, path, retry: run.preview_retries?.[nodeId] });
      if (hasExtension(path, IMAGE_EXTS)) {
        images.push({
          src,
          alt: t('console.previewImageAlt', { node: nodeId }),
          filename: fileName(path) || `${nodeId}.png`,
          runId: run.run_id,
          nodeId,
        });
      } else if (hasExtension(path, HTML_EXTS)) {
        html.push({ src, filename: fileName(path) || `${nodeId}.html`, runId: run.run_id, nodeId });
      }
    }
  }
  return { images, html };
}

export default function ConsolePreviewGrid({ previews, titleOf = id => id, t }: {
  previews: ConsolePreviews;
  /** The name of a step, as on the canvas. */
  titleOf?: (nodeId: string, runId: string) => string;
  t: TFunction;
}) {
  const openLightbox = useSetAtom(openLightboxAtom);
  const setHtmlPreviewState = useSetAtom(htmlPreviewStateAtom);
  const { images, html } = previews;

  if (images.length === 0 && html.length === 0) {
    return <div className="console-empty">{t('console.emptyOutputs')}</div>;
  }

  return (
    <div className="console-preview-grid">
      {images.map((img, idx) => (
        <div
          key={`img-${img.runId}-${img.nodeId}`}
          className="console-preview-image"
          onDoubleClick={() => openLightbox({
            images: images.map(image => ({ src: image.src, alt: image.alt, filename: image.filename })),
            index: idx,
          })}
          title={t('console.previewImageTitle')}
        >
          <img
            src={img.src}
            alt={img.alt}
            onError={e => { (e.target as HTMLImageElement).style.display = 'none'; }}
          />
          <div className="console-preview-caption">
            <span>{titleOf(img.nodeId, img.runId)}</span>
            <button
              className="btn btn-xs btn-ghost console-preview-open"
              onClick={e => { e.stopPropagation(); openInWindow(img.src, img.filename); }}
              title={t('console.openPreviewTitle')}
            >
              <Icon name="link" size={10} />
            </button>
          </div>
        </div>
      ))}
      {html.map(item => (
        <div
          key={`html-${item.runId}-${item.nodeId}`}
          className="console-preview-card"
          onClick={() => setHtmlPreviewState({ src: item.src, filename: item.filename })}
          title={t('console.previewHtmlTitle')}
        >
          <div className="console-preview-card-frame">
            <iframe
              src={item.src}
              title={t('console.previewFrameTitle', { node: item.nodeId })}
              sandbox="allow-scripts"
              referrerPolicy="no-referrer"
              loading="lazy"
            />
          </div>
          <div className="console-preview-card-footer">
            <span className="console-preview-card-name" title={item.filename}>
              <Icon name="file" size={10} /> {titleOf(item.nodeId, item.runId)}
            </span>
            <div className="console-preview-card-actions">
              <span className="console-preview-badge">{t('console.previewHtmlBadge')}</span>
              <button
                className="btn btn-xs btn-ghost console-preview-open"
                onClick={e => { e.stopPropagation(); openInWindow(item.src, item.filename); }}
                title={t('console.openPreviewTitle')}
              >
                <Icon name="link" size={10} />
              </button>
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
