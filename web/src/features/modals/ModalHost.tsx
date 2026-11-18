// Mounts the modal that is open in the registry, the AI drawer, and the
// full-window previews, each only while it is open. Their code arrives on
// first use (React.lazy), and a modal that throws takes down only itself.

import { Suspense, lazy, type ReactNode } from 'react';
import { useAtom, useAtomValue, useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import ErrorBoundary from '../../components/layout/ErrorBoundary';
import ConsolePanelSlot from '../../components/layout/ConsolePanelSlot';
import { Spinner } from '../../components/ui/Spinner';
import { setSetting } from '../../settings/store';
import { useRuns } from '../../state/runs';
import { cloudPreviewSelectionAtom } from '../../state/cloudPreview';
import { htmlPreviewStateAtom, lightboxImagesAtom, lightboxIndexAtom, lightboxOpenAtom } from '../../state/lightboxAtoms';
import type { SampleSheetRun } from '../../components/modals/BatchSampleSheetModal';
import type { RecentWorkflow } from '../../state/recentWorkflows';
import type { ObjectInfo, Workflow } from '../../types';
import { closeModal, MODALS, useActiveModal, useModalOpen, type ModalArgs, type ModalId, type OpenModal } from './modalRegistry';
import { useBulkParamApply } from './useBulkParamApply';

const ImageLightbox = lazy(() => import('../../components/modals/ImageLightbox'));
const HtmlPreviewModal = lazy(() => import('../../components/modals/HtmlPreviewModal'));
const CloudOutputPreviewModal = lazy(() => import('../../components/modals/CloudOutputPreviewModal'));

/** What the modals act on and report back to: the open workflow and the shell's handlers. */
export interface ModalShell {
  workflow: Workflow;
  objectInfo: ObjectInfo;
  /** The console has the canvas to itself: the AI drawer stays mounted but out of sight. */
  consoleExclusive: boolean;
  /** Receives the AI drawer's element while it is on screen, for the layout to measure. */
  aiDrawerRef: (element: HTMLElement | null) => void;
  updateWorkflow: (next: Workflow) => void;
  importWorkflow: (workflow: Workflow) => void;
  applyWorkflow: (workflow: Workflow) => void;
  submitBatch: (runs: SampleSheetRun[]) => void;
  focusNode: (nodeId: string) => void;
  openRecent: (entry: RecentWorkflow) => void | Promise<void>;
  openCloudWorkflow: (id: string) => void;
  newCloudWorkflow: () => void;
}

// What the spinner says while a modal's code loads.
const LOADING_KEYS: Partial<Record<ModalId, string>> = {
  outputDiff: 'outputDiff.loading',
  doctor: 'doctor.loading',
  bulkParams: 'paramBulk.loading',
  toolAtlas: 'toolAtlas.loading',
};

function Loading({ id }: { id: ModalId }) {
  const { t } = useTranslation();
  return <div className="modal-overlay"><Spinner size="lg" label={t(LOADING_KEYS[id] ?? 'common.loading')} /></div>;
}

function Surface({ name, fallback, children }: { name: string; fallback: ReactNode; children: ReactNode }) {
  return (
    <ErrorBoundary name={name} variant="overlay">
      <Suspense fallback={fallback}>{children}</Suspense>
    </ErrorBoundary>
  );
}

/** Subscribes to the run list only while the comparison is open. */
function OutputDiff({ onClose }: { onClose: () => void }) {
  const runs = useRuns();
  const Modal = MODALS.outputDiff.component;
  return <Modal runs={runs} onClose={onClose} />;
}

function BulkParams({ shell, args, onClose }: { shell: ModalShell; args: ModalArgs['bulkParams']; onClose: () => void }) {
  const { nodes, apply } = useBulkParamApply(shell.workflow, args.nodeIds, shell.updateWorkflow);
  const Modal = MODALS.bulkParams.component;
  return <Modal nodes={nodes} onApply={apply} onClose={onClose} />;
}

function ExclusiveModal({ open, shell }: { open: OpenModal; shell: ModalShell }) {
  const close = () => closeModal(open.id);
  switch (open.id) {
    case 'export': {
      const Modal = MODALS.export.component;
      return <Modal workflow={shell.workflow} onClose={close} />;
    }
    case 'import': {
      const Modal = MODALS.import.component;
      return <Modal onImport={shell.importWorkflow} onClose={close} />;
    }
    case 'outputDiff':
      return <OutputDiff onClose={close} />;
    case 'bulkParams':
      return <BulkParams shell={shell} args={open.args as ModalArgs['bulkParams']} onClose={close} />;
    case 'doctor': {
      const Modal = MODALS.doctor.component;
      return (
        <Modal
          workflow={shell.workflow}
          objectInfo={shell.objectInfo}
          onClose={close}
          onJumpToNode={id => { shell.focusNode(id); close(); }}
        />
      );
    }
    case 'batchSheet': {
      const Modal = MODALS.batchSheet.component;
      return <Modal workflow={shell.workflow} onSubmit={shell.submitBatch} onClose={close} />;
    }
    case 'gettingStarted': {
      const Modal = MODALS.gettingStarted.component;
      // Closed once, it does not open by itself at the next start.
      const dismiss = () => { setSetting('bionodulo.getting_started.dismissed', true); close(); };
      return <Modal onClose={dismiss} onOpenRecent={shell.openRecent} />;
    }
    case 'shortcuts': {
      const Modal = MODALS.shortcuts.component;
      return <Modal onClose={close} />;
    }
    case 'openWorkflow': {
      const Modal = MODALS.openWorkflow.component;
      return <Modal onOpen={shell.openCloudWorkflow} onNew={shell.newCloudWorkflow} onClose={close} />;
    }
    case 'toolAtlas': {
      const Modal = MODALS.toolAtlas.component;
      const args = open.args as ModalArgs['toolAtlas'];
      return <Modal objectInfo={shell.objectInfo} onAddNode={args.onAddNode} onClose={close} />;
    }
    case 'ai':
      return null;
  }
}

function Previews() {
  const lightboxOpen = useAtomValue(lightboxOpenAtom);
  const lightboxImages = useAtomValue(lightboxImagesAtom);
  const lightboxIndex = useAtomValue(lightboxIndexAtom);
  const setLightboxOpen = useSetAtom(lightboxOpenAtom);
  const [htmlPreview, setHtmlPreview] = useAtom(htmlPreviewStateAtom);
  const cloudPreview = useAtomValue(cloudPreviewSelectionAtom);
  const { t } = useTranslation();
  const name = t('errorBoundary.dialogName');
  return (
    <>
      {lightboxOpen && lightboxImages.length > 0 && (
        <Surface name={name} fallback={null}>
          <ImageLightbox images={lightboxImages} initialIndex={lightboxIndex} onClose={() => setLightboxOpen(false)} />
        </Surface>
      )}
      {htmlPreview && (
        <Surface name={name} fallback={null}>
          <HtmlPreviewModal src={htmlPreview.src} filename={htmlPreview.filename} onClose={() => setHtmlPreview(null)} />
        </Surface>
      )}
      {cloudPreview && (
        <Surface name={name} fallback={null}>
          <CloudOutputPreviewModal />
        </Surface>
      )}
    </>
  );
}

export function ModalHost({ shell }: { shell: ModalShell }) {
  const { t } = useTranslation();
  const active = useActiveModal();
  const aiOpen = useModalOpen('ai');
  const AIWorkflowModal = MODALS.ai.component;
  const name = t('errorBoundary.dialogName');
  return (
    <>
      {active && (
        <Surface key={active.id} name={name} fallback={<Loading id={active.id} />}>
          <ExclusiveModal open={active} shell={shell} />
        </Surface>
      )}
      {aiOpen && (
        <ConsolePanelSlot suspended={shell.consoleExclusive}>
          <Surface name={name} fallback={null}>
            <AIWorkflowModal
              presentationHidden={shell.consoleExclusive}
              drawerRef={shell.aiDrawerRef}
              workflow={shell.workflow}
              onClose={() => closeModal('ai')}
              onApplyWorkflow={shell.applyWorkflow}
            />
          </Surface>
        </ConsolePanelSlot>
      )}
      <Previews />
    </>
  );
}

export default ModalHost;
