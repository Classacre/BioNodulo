// Mounts the modal that is open in the registry and the full-window
// previews, each only while it is open. Their code arrives on
// first use (React.lazy). A modal whose code does not arrive, or that throws,
// takes down only itself: its error is a dialog that closes it. The modals
// read the open workflow, the catalogue and the storage scope from the atoms
// the shell publishes, and act on the editor through the command services.

import { lazy, memo } from 'react';
import { useAtom, useAtomValue, useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import { getCommandContext, type CommandServices } from '../../commands/context';
import { LazySurface } from '../../components/layout/ErrorBoundary';
import { Dialog } from '../../components/ui/Dialog';
import { Spinner } from '../../components/ui/Spinner';
import { useRuns } from '../../state/runs';
import { cloudPreviewSelectionAtom } from '../../state/cloudPreview';
import { htmlPreviewStateAtom, lightboxImagesAtom, lightboxIndexAtom, lightboxOpenAtom } from '../../state/lightboxAtoms';
import { nodeCatalogAtom, openWorkflowAtom } from '../../state/openTab';
import { browserStorageScopeAtom } from '../../state/ownership';
import type { ObjectInfo, Workflow } from '../../types';
import { locateNode } from '../issues/locateNode';
import { closeModal, MODALS, useActiveModal, type ModalArgs, type ModalId, type OpenModal } from './modalRegistry';
import { useBulkParamApply } from './useBulkParamApply';
import { useRestoreVersion } from './useRestoreVersion';

const ImageLightbox = lazy(() => import('../../components/modals/ImageLightbox'));
const HtmlPreviewModal = lazy(() => import('../../components/modals/HtmlPreviewModal'));
const CloudOutputPreviewModal = lazy(() => import('../../components/modals/CloudOutputPreviewModal'));

/** What a modal does to the editor, as the shell offers it when the modal acts. */
function editor<K extends keyof CommandServices>(name: K): CommandServices[K] {
  const services = getCommandContext()?.services;
  if (!services) throw new Error(`The editor is not there to ${String(name)}`);
  return services[name];
}

// What the spinner says while a modal's code loads.
const LOADING_KEYS: Partial<Record<ModalId, string>> = {
  outputDiff: 'outputDiff.loading',
  doctor: 'doctor.loading',
  bulkParams: 'paramBulk.loading',
  toolAtlas: 'toolAtlas.loading',
};

/**
 * While a modal's code is on its way: a dialog with its own Close, so a
 * download that hangs never holds the window; Escape closes it too.
 */
function Loading({ id }: { id: ModalId }) {
  const { t } = useTranslation();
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

/** Subscribes to the run list only while the comparison is open. */
function OutputDiff({ args, onClose }: { args?: ModalArgs['outputDiff']; onClose: () => void }) {
  const runs = useRuns();
  const Modal = MODALS.outputDiff.component;
  return <Modal runs={runs} initialLeftRunId={args?.leftRunId} initialRightRunId={args?.rightRunId} onClose={onClose} />;
}

function BulkParams({ workflow, args, onClose }: { workflow: Workflow; args: ModalArgs['bulkParams']; onClose: () => void }) {
  const { nodes, apply } = useBulkParamApply(workflow, args.nodeIds, next => editor('editNodes')(next.nodes));
  const Modal = MODALS.bulkParams.component;
  return <Modal nodes={nodes} onApply={apply} onClose={onClose} />;
}

/** The saved versions of the shared workflow; restoring one replaces the open workflow for everyone in the room. */
function Versions({ workflow, onClose }: { workflow: Workflow; onClose: () => void }) {
  const restore = useRestoreVersion(workflow, next => editor('replaceOpenWorkflow')(next));
  const Modal = MODALS.versions.component;
  return <Modal workflowId={workflow.id ?? ''} isOpen onClose={onClose} onRestore={restore} />;
}

function ExclusiveModal({ open, workflow, objectInfo }: { open: OpenModal; workflow: Workflow; objectInfo: ObjectInfo }) {
  const scope = useAtomValue(browserStorageScopeAtom);
  const close = () => closeModal(open.id);
  switch (open.id) {
    case 'export': {
      const Modal = MODALS.export.component;
      return <Modal workflow={workflow} objectInfo={objectInfo} onExported={wf => editor('markExported')(wf)} onClose={close} />;
    }
    case 'import': {
      const Modal = MODALS.import.component;
      return <Modal onImport={wf => editor('importWorkflow')(wf)} onClose={close} />;
    }
    case 'outputDiff':
      return <OutputDiff args={open.args as ModalArgs['outputDiff'] | undefined} onClose={close} />;
    case 'bulkParams':
      return <BulkParams workflow={workflow} args={open.args as ModalArgs['bulkParams']} onClose={close} />;
    case 'doctor': {
      const Modal = MODALS.doctor.component;
      return (
        <Modal
          workflow={workflow}
          objectInfo={objectInfo}
          onClose={close}
          onJumpToNode={location => { void locateNode(location); close(); }}
        />
      );
    }
    case 'batchSheet': {
      const Modal = MODALS.batchSheet.component;
      return <Modal workflow={workflow} objectInfo={objectInfo} onSubmit={samples => editor('runSampleSheet')(samples)} onClose={close} />;
    }
    case 'gettingStarted': {
      const Modal = MODALS.gettingStarted.component;
      return <Modal onClose={close} onOpenRecent={entry => editor('openRecentWorkflow')(entry)} />;
    }
    case 'shortcuts': {
      const Modal = MODALS.shortcuts.component;
      return <Modal onClose={close} />;
    }
    case 'openWorkflow': {
      const Modal = MODALS.openWorkflow.component;
      return <Modal onOpen={id => editor('openCloudWorkflow')(id)} onNew={() => editor('newCloudWorkflow')()} onClose={close} />;
    }
    case 'toolAtlas': {
      const Modal = MODALS.toolAtlas.component;
      const args = open.args as ModalArgs['toolAtlas'];
      return <Modal objectInfo={objectInfo} onAddNode={args.onAddNode} onClose={close} />;
    }
    case 'missingTools': {
      const Modal = MODALS.missingTools.component;
      const args = open.args as ModalArgs['missingTools'];
      return (
        <Modal
          tools={args.tools}
          installable={args.installable}
          environmentPresent={args.environmentPresent}
          onChoice={args.onChoice}
          onClose={close}
        />
      );
    }
    case 'share': {
      const Modal = MODALS.share.component;
      return <Modal workflowId={workflow.id ?? null} isOpen onClose={close} />;
    }
    case 'invite': {
      const Modal = MODALS.invite.component;
      return <Modal onClose={close} />;
    }
    case 'versions':
      return <Versions workflow={workflow} onClose={close} />;
    case 'audit': {
      const Modal = MODALS.audit.component;
      return <Modal workflowId={workflow.id ?? ''} isOpen onClose={close} />;
    }
    case 'recentlyClosed': {
      const Modal = MODALS.recentlyClosed.component;
      return <Modal scope={scope} onReopen={key => { void editor('reopenClosedTab')(key); }} onClose={close} />;
    }
  }
}

/** The open registry modal, drawn with the open workflow as the shell last drew it. */
function OpenRegistryModal({ open }: { open: OpenModal }) {
  const workflow = useAtomValue(openWorkflowAtom);
  const objectInfo = useAtomValue(nodeCatalogAtom);
  if (!workflow) return null;
  return <ExclusiveModal open={open} workflow={workflow} objectInfo={objectInfo} />;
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
