import { useEffect, useState, useCallback, type KeyboardEvent } from 'react';
import { useTranslation } from 'react-i18next';
import Icon from '../ui/Icon';
import { FullscreenOverlay } from '../ui/FullscreenOverlay';
import '../../i18n/locales/en-surfaces/imageLightbox';

export interface LightboxImage {
  src: string;
  alt: string;
  filename: string;
}

interface ImageLightboxProps {
  images: LightboxImage[];
  initialIndex: number;
  onClose: () => void;
}

export default function ImageLightbox({ images, initialIndex, onClose }: ImageLightboxProps) {
  const { t } = useTranslation();
  const [index, setIndex] = useState(initialIndex);
  const [zoomed, setZoomed] = useState(false);
  const [loading, setLoading] = useState(true);

  // Opening it again on another image while it is open starts there.
  useEffect(() => {
    setIndex(initialIndex);
    setZoomed(false);
    setLoading(true);
  }, [initialIndex]);

  const current = images[index];
  const total = images.length;

  const goPrev = useCallback(() => {
    if (total <= 1) return;
    setIndex(i => (i - 1 + total) % total);
    setZoomed(false);
    setLoading(true);
  }, [total]);

  const goNext = useCallback(() => {
    if (total <= 1) return;
    setIndex(i => (i + 1) % total);
    setZoomed(false);
    setLoading(true);
  }, [total]);

  const handleSave = useCallback(() => {
    if (!current) return;
    const a = document.createElement('a');
    a.href = current.src;
    a.download = current.filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  }, [current]);

  // Arrow keys page through the images; Escape belongs to the overlay.
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'ArrowLeft') goPrev();
    else if (event.key === 'ArrowRight') goNext();
  };

  if (!current) return null;

  return (
    <FullscreenOverlay label={current.filename} onClose={onClose} onKeyDown={onKeyDown}>
      {/* Close button (top-right) */}
      <button className="lightbox-close" onClick={onClose} title={t('imageLightbox.closeEsc')} aria-label={t('imageLightbox.closeEsc')}>
        <Icon name="close" size={20} />
      </button>

      {/* Prev arrow */}
      {total > 1 && (
        <button className="lightbox-nav lightbox-nav-prev" onClick={goPrev} title={t('imageLightbox.previous')} aria-label={t('imageLightbox.previous')}>
          <Icon name="chevronLeft" size={32} />
        </button>
      )}

      {/* Image container */}
      <div className="lightbox-image-wrap">
        {loading && <div className="lightbox-spinner"><Icon name="spinner" size={32} /></div>}
        <img
          src={current.src}
          alt={current.alt}
          className={`lightbox-image ${zoomed ? 'zoomed' : ''}`}
          onLoad={() => setLoading(false)}
          onDoubleClick={() => setZoomed(z => !z)}
          draggable={false}
        />
      </div>

      {/* Next arrow */}
      {total > 1 && (
        <button className="lightbox-nav lightbox-nav-next" onClick={goNext} title={t('imageLightbox.next')} aria-label={t('imageLightbox.next')}>
          <Icon name="chevronRight" size={32} />
        </button>
      )}

      {/* Bottom toolbar */}
      <div className="lightbox-toolbar">
        <span className="lightbox-counter">{index + 1} / {total}</span>
        <span className="lightbox-filename" title={current.filename}>{current.filename}</span>
        <div style={{ flex: 1 }} />
        <button className="btn btn-sm btn-ghost" onClick={handleSave} title={t('imageLightbox.saveImage')}>
          <Icon name="download" size={14} /> {t('common.save')}
        </button>
      </div>
    </FullscreenOverlay>
  );
}
