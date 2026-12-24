// Mounts the modal that is open in the registry and the full-window
// previews, each only while it is open. Their code arrives on
// first use (React.lazy). A modal whose code does not arrive, or that throws,
// takes down only itself: its error is a dialog that closes it. The modals
// read the open workflow, the catalogue and the storage scope from the atoms
// the shell publishes, and act on the editor through the command services
// (OpenModal.tsx, loaded with the first modal).

import { lazy, memo } from 'react';
import { useAtom, useAtomValue, useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import { LazySurface } from '../../components/layout/ErrorBoundary';
import { DelayedLoadingDialog } from '../../components/ui/DelayedLoadingDialog';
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

/** While a modal's code is on its way: the loading dialog, with its own Close. */
function Loading({ id }: { id: ModalId }) {
  const { t } = useTranslation();
  const close = () => closeModal(id);
  return (
    <DelayedLoadingDialog
      title={t(LOADING_KEYS[id] ?? 'common.loading')}
      onClose={close}
      footer={<button type="button" className="btn" onClick={close}>{t('common.close')}</button>}
    />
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
  const closeCloudPreview = () => setCloudPreview(null);
  const loading = (close: () => void) => <DelayedLoadingDialog title={t('common.loading')} onClose={close} />;
  return (
    <>
      {lightboxOpen && lightboxImages.length > 0 && (
        <LazySurface name={name} fallback={loading(closeLightbox)} onClose={closeLightbox}>
          <ImageLightbox images={lightboxImages} initialIndex={lightboxIndex} onClose={closeLightbox} />
        </LazySurface>
      )}
      {htmlPreview && (
        <LazySurface name={name} fallback={loading(closeHtmlPreview)} onClose={closeHtmlPreview}>
          <HtmlPreviewModal src={htmlPreview.src} filename={htmlPreview.filename} onClose={closeHtmlPreview} />
        </LazySurface>
      )}
      {cloudPreview && (
        <LazySurface name={name} fallback={loading(closeCloudPreview)} onClose={closeCloudPreview}>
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
