// Mounts the modal that is open in the registry and the full-window
// previews, each only while it is open. Their code arrives on
// first use (React.lazy). A modal whose code does not arrive, or that throws,
// takes down only itself: its error is a dialog that closes it.

import { lazy } from 'react';
import { useAtom, useAtomValue, useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import { LazySurface } from '../../components/layout/ErrorBoundary';
import { Spinner } from '../../components/ui/Spinner';
import { useRuns } from '../../state/runs';
import { cloudPreviewSelectionAtom } from '../../state/cloudPreview';
import { htmlPreviewStateAtom, lightboxImagesAtom, lightboxIndexAtom, lightboxOpenAtom } from '../../state/lightboxAtoms';
import type { SampleSheetRun } from '../../components/modals/BatchSampleSheetModal';
import type { RecentWorkflow } from '../../state/recentWorkflows';
import type { ObjectInfo, Workflow } from '../../types';
import type { BrowserStorageScope } from '../../utils/browserStorageScope';
import { locateNode } from '../issues/locateNode';
import { closeModal, MODALS, useActiveModal, type ModalArgs, type ModalId, type OpenModal } from './modalRegistry';
import { useBulkParamApply } from './useBulkParamApply';
import { useRestoreVersion } from './useRestoreVersion';

const ImageLightbox = lazy(() => import('../../components/modals/ImageLightbox'));
const HtmlPreviewModal = lazy(() => import('../../components/modals/HtmlPreviewModal'));
const CloudOutputPreviewModal = lazy(() => import('../../components/modals/CloudOutputPreviewModal'));

/** What the modals act on and report back to: the open workflow and the shell's handlers. */
export interface ModalShell {
  workflow: Workflow;
  objectInfo: ObjectInfo;
  updateWorkflow: (next: Workflow) => void;
  /**
   * The open workflow's nodes after an edit made from them as shown: what it
   * changed is applied, also to the open room, and a node that changed
   * meanwhile keeps its change.
   */
  editNodes: (nodes: Workflow['nodes']) => void;
  importWorkflow: (workflow: Workflow) => void;
  /** What the AI assistant does with a workflow it built. */
  applyWorkflow: (workflow: Workflow) => void;
  /** The workflow went out whole, in a file that can be imported again. */
  markExported: (workflow: Workflow) => void;
  /** Resolves to the ids of the runs the sheet started. */
  submitBatch: (runs: SampleSheetRun[]) => Promise<readonly string[]>;
  focusNode: (nodeId: string) => void;
  openRecent: (entry: RecentWorkflow) => void | Promise<void>;
  openCloudWorkflow: (id: string) => void;
  newCloudWorkflow: () => void;
  /** The account whose closed workflows "Recently closed" lists, and how one is opened again. */
  closedTabScope: BrowserStorageScope;
  reopenClosedTab: (key: string) => void;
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

/** Subscribes to the run list only while the comparison is open. */
function OutputDiff({ args, onClose }: { args?: ModalArgs['outputDiff']; onClose: () => void }) {
  const runs = useRuns();
  const Modal = MODALS.outputDiff.component;
  return <Modal runs={runs} initialLeftRunId={args?.leftRunId} initialRightRunId={args?.rightRunId} onClose={onClose} />;
}

function BulkParams({ shell, args, onClose }: { shell: ModalShell; args: ModalArgs['bulkParams']; onClose: () => void }) {
  const { nodes, apply } = useBulkParamApply(shell.workflow, args.nodeIds, next => shell.editNodes(next.nodes));
  const Modal = MODALS.bulkParams.component;
  return <Modal nodes={nodes} onApply={apply} onClose={onClose} />;
}

/** The saved versions of the shared workflow; restoring one replaces the open workflow for everyone in the room. */
function Versions({ shell, onClose }: { shell: ModalShell; onClose: () => void }) {
  const restore = useRestoreVersion(shell.workflow, shell.updateWorkflow);
  const Modal = MODALS.versions.component;
  return <Modal workflowId={shell.workflow.id ?? ''} isOpen onClose={onClose} onRestore={restore} />;
}

function ExclusiveModal({ open, shell }: { open: OpenModal; shell: ModalShell }) {
  const close = () => closeModal(open.id);
  switch (open.id) {
    case 'export': {
      const Modal = MODALS.export.component;
      return <Modal workflow={shell.workflow} objectInfo={shell.objectInfo} onExported={shell.markExported} onClose={close} />;
    }
    case 'import': {
      const Modal = MODALS.import.component;
      return <Modal onImport={shell.importWorkflow} onClose={close} />;
    }
    case 'outputDiff':
      return <OutputDiff args={open.args as ModalArgs['outputDiff'] | undefined} onClose={close} />;
    case 'bulkParams':
      return <BulkParams shell={shell} args={open.args as ModalArgs['bulkParams']} onClose={close} />;
    case 'doctor': {
      const Modal = MODALS.doctor.component;
      return (
        <Modal
          workflow={shell.workflow}
          objectInfo={shell.objectInfo}
          onClose={close}
          onJumpToNode={location => { void locateNode(location); close(); }}
        />
      );
    }
    case 'batchSheet': {
      const Modal = MODALS.batchSheet.component;
      return <Modal workflow={shell.workflow} objectInfo={shell.objectInfo} onSubmit={shell.submitBatch} onClose={close} />;
    }
    case 'gettingStarted': {
      const Modal = MODALS.gettingStarted.component;
      return <Modal onClose={close} onOpenRecent={shell.openRecent} />;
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
      return <Modal workflowId={shell.workflow.id ?? null} isOpen onClose={close} />;
    }
    case 'invite': {
      const Modal = MODALS.invite.component;
      return <Modal onClose={close} />;
    }
    case 'versions':
      return <Versions shell={shell} onClose={close} />;
    case 'audit': {
      const Modal = MODALS.audit.component;
      return <Modal workflowId={shell.workflow.id ?? ''} isOpen onClose={close} />;
    }
    case 'recentlyClosed': {
      const Modal = MODALS.recentlyClosed.component;
      return <Modal scope={shell.closedTabScope} onReopen={shell.reopenClosedTab} onClose={close} />;
    }
  }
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

export function ModalHost({ shell }: { shell: ModalShell }) {
  const { t } = useTranslation();
  const active = useActiveModal();
  const name = t('errorBoundary.dialogName');
  return (
    <>
      {active && (
        <LazySurface key={active.id} name={name} fallback={<Loading id={active.id} />} onClose={() => closeModal(active.id)}>
          <ExclusiveModal open={active} shell={shell} />
        </LazySurface>
      )}
      <Previews />
    </>
  );
}

export default ModalHost;
