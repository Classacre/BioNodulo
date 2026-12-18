// Mounts the modal that is open in the registry and the full-window
// previews, each only while it is open. Their code arrives on
// first use (React.lazy). A modal whose code does not arrive, or that throws,
// takes down only itself: its error is a dialog that closes it. The modals
// read the open workflow, the catalogue and the storage scope from the atoms
// the shell publishes, and act on the editor through the command services
// (OpenModal.tsx, loaded with the first modal).

import { lazy, memo, useEffect, useState } from 'react';
import { useAtom, useAtomValue, useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import { LazySurface } from '../../components/layout/ErrorBoundary';
import { Dialog } from '../../components/ui/Dialog';
import { Spinner } from '../../components/ui/Spinner';
import { cloudPreviewSelectionAtom } from '../../state/cloudPreview';
import { htmlPreviewStateAtom, lightboxImagesAtom, lightboxIndexAtom, lightboxOpenAtom } from '../../state/lightboxAtoms';
import { closeModal, useActiveModal, type ModalId } from './modalRegistry';

const OpenRegistryModal = lazy(() => import('./OpenModal'));
const ImageLightbox = lazy(() => import('../../components/modals/ImageLightbox'));
const HtmlPreviewModal = lazy(() => import('../../components/modals/HtmlPreviewModal'));
const CloudOutputPreviewModal = lazy(() => import('../../components/modals/CloudOutputPreviewModal'));

// What the spinner says while a modal's code loads.
const LOADING_KEYS: Partial<Record<ModalId, string>> = {
  outputDiff: 'outputDiff.loading',
  doctor: 'doctor.loading',
  bulkParams: 'paramBulk.loading',
  toolAtlas: 'toolAtlas.loading',
};

// React keeps a Suspense fallback it has shown for at least 300 ms, so a
// modal whose code arrives at once still opens about 300 ms after it was
// asked for. The loading dialog waits past that, so such a modal opens with
// nothing drawn before it.
const LOADING_DIALOG_DELAY_MS = 400;

/**
 * While a modal's code is on its way: nothing at first, then a dialog with its
 * own Close, so a download that hangs never holds the window; Escape closes it too.
 */
function Loading({ id }: { id: ModalId }) {
  const { t } = useTranslation();
  const [shown, setShown] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setShown(true), LOADING_DIALOG_DELAY_MS);
    return () => clearTimeout(timer);
  }, []);
  if (!shown) return null;
  const label = t(LOADING_KEYS[id] ?? 'common.loading');
  const close = () => closeModal(id);
  return (
    <Dialog
      title={label}
      size="sm"
      onClose={close}
      footer={<button type="button" className="btn" onClick={close}>{t('common.close')}</button>}
    >
      <Spinner size="lg" label={label} />
    </Dialog>
  );
}

function Previews() {
  const lightboxOpen = useAtomValue(lightboxOpenAtom);
  const lightboxImages = useAtomValue(lightboxImagesAtom);
  const lightboxIndex = useAtomValue(lightboxIndexAtom);
  const setLightboxOpen = useSetAtom(lightboxOpenAtom);
  const [htmlPreview, setHtmlPreview] = useAtom(htmlPreviewStateAtom);
  const [cloudPreview, setCloudPreview] = useAtom(cloudPreviewSelectionAtom);
  const { t } = useTranslation();
  const name = t('errorBoundary.dialogName');
  const closeLightbox = () => setLightboxOpen(false);
  const closeHtmlPreview = () => setHtmlPreview(null);
  return (
    <>
      {lightboxOpen && lightboxImages.length > 0 && (
        <LazySurface name={name} onClose={closeLightbox}>
          <ImageLightbox images={lightboxImages} initialIndex={lightboxIndex} onClose={closeLightbox} />
        </LazySurface>
      )}
      {htmlPreview && (
        <LazySurface name={name} onClose={closeHtmlPreview}>
          <HtmlPreviewModal src={htmlPreview.src} filename={htmlPreview.filename} onClose={closeHtmlPreview} />
        </LazySurface>
      )}
      {cloudPreview && (
        <LazySurface name={name} onClose={() => setCloudPreview(null)}>
          <CloudOutputPreviewModal />
        </LazySurface>
      )}
    </>
  );
}

/** Takes nothing from the shell, so a render of the shell does not draw the open modal again. */
export const ModalHost = memo(function ModalHost() {
  const { t } = useTranslation();
  const active = useActiveModal();
  const name = t('errorBoundary.dialogName');
  return (
    <>
      {active && (
        <LazySurface key={active.id} name={name} fallback={<Loading id={active.id} />} onClose={() => closeModal(active.id)}>
          <OpenRegistryModal open={active} />
        </LazySurface>
      )}
      <Previews />
    </>
  );
});

export default ModalHost;
