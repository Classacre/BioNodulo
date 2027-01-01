// What a ?doi= link does (useDoiFlow.ts): runs the flow of doi/doiFlow.ts in a
// tab of its own, and says in the status island and in messages how far it is.
import type { Dispatch, SetStateAction } from 'react';
import { cloudWriteContext, createCloudWorkflow } from '../../api/website';
import type { DoiTelemetry } from '../../components/layout/status-island/DoiTelemetryPanel';
import { runDoiFlow, type DoiUploadRequest } from '../../doi/doiFlow';
import '../../i18n/locales/en-surfaces/doiFlow';
import { logError } from '../../state/logging';
import { toast } from '../../state/notifications';
import type { Workflow } from '../../types';
import { createWorkflowId } from '../../utils/workflowId';
import { saveMarks } from '../auditLog/saveMarks';
import type { DoiFlowHost } from './useDoiFlow';

function emptyWorkflow(name: string): Workflow {
  return {
    id: createWorkflowId(), version: '2.0', app: 'bionodulo', name, description: '',
    nodes: [], edges: [], outputs: {}, parameters: [],
  };
}

export function followDoiLink(doi: string, host: DoiFlowHost, { setTelemetry, setUploadRequest }: {
  setTelemetry: Dispatch<SetStateAction<DoiTelemetry>>;
  setUploadRequest: (request: DoiUploadRequest | null) => void;
}): void {
  const {
    editorMode, objectInfo, signedIn, cloudConfig, workflowsRef, addWorkflow, addCloudWorkflow, setWorkflow, updateWorkflow,
    saveCloudWorkflowNow, canvasRef, t,
  } = host;
  let doiTabId: string | undefined;
  let doiCloudTabId: string | undefined;
  let doiPhase = 'starting';
  const targetIndex = () => {
    if (!doiTabId) throw new Error('DOI workflow tab is unavailable');
    const index = workflowsRef.current.findIndex(wf => wf.id === doiTabId);
    if (index < 0) throw new Error('DOI workflow tab was closed');
    return index;
  };
  const settle = (result: DoiTelemetry['result']) => setTelemetry(prev => ({ ...prev, active: false, result }));
  void runDoiFlow(doi, {
    objectInfo,
    // In editor mode, try the cookie-authenticated cloud endpoint even if
    // /api/me has not yet populated authUser. A genuine guest falls back.
    signedIn: signedIn || editorMode,
    createCloudTab: async (name) => {
      doiPhase = 'creating-cloud-tab';
      try {
        const context = cloudWriteContext(cloudConfig?.user?.id, cloudConfig?.team?.id);
        if (!context) throw new Error('Cloud write identity unavailable');
        const created = await createCloudWorkflow(name, context);
        if (!created.id) throw new Error('Cloud workflow has no ID');
        doiTabId = created.id;
        doiCloudTabId = created.id;
        addCloudWorkflow(created);
      } catch (error) {
        toast.info(t('doiFlow.localDraftTitle'), { id: 'doi-local-draft', message: t('doiFlow.localDraftHint') });
        throw error;
      }
    },
    addLocalTab: (name) => {
      doiPhase = 'creating-local-tab';
      doiTabId = addWorkflow(emptyWorkflow(name));
    },
    renameActive: (name) => {
      doiPhase = 'building';
      updateWorkflow(targetIndex(), { name });
    },
    assertTargetTabOpen: () => { targetIndex(); },
    setWorkflow: (updater) => setWorkflow(targetIndex(), updater),
    noteAssistant: () => { if (doiTabId) saveMarks.note(doiTabId, 'assistant'); },
    persistWorkflow: async () => {
      doiPhase = 'saving';
      const target = workflowsRef.current[targetIndex()];
      if (!doiCloudTabId) return;
      if (!target || target.id !== doiCloudTabId) throw new Error('DOI workflow tab is unavailable');
      await saveCloudWorkflowNow(target);
    },
    frameWorkflow: () => {
      if (doiTabId) canvasRef.current?.frameWorkflow(doiTabId);
    },
    setUploadRequest,
    onProgress: (line) => {
      // An empty line ends the stage lines; the outcome callback settles the title.
      setTelemetry(prev => (line ? { ...prev, active: true, result: 'running', lines: [...prev.lines, line] } : { ...prev, active: false }));
    },
    onAnalysisMetrics: ({ model, inputTokens, outputTokens }) => {
      setTelemetry(prev => ({
        ...prev,
        model: model ?? prev.model,
        inputTokens: inputTokens ?? prev.inputTokens,
        outputTokens: outputTokens ?? prev.outputTokens,
      }));
    },
    notify: {
      loading: (title, id) => toast.loading(title, { id }),
      success: (title, id, message) => {
        settle('succeeded');
        toast.success(title, { id, message });
      },
      info: (title, id, message) => {
        settle('succeeded');
        toast.info(title, { id, message, duration: 8000 });
      },
      error: (title, id, message) => {
        settle('failed');
        toast.error(title, { id, message });
      },
      dismiss: (id) => {
        settle('cancelled');
        toast.dismiss(id);
      },
      guestBanner: () => toast.show({
        id: 'doi-guest-banner',
        tone: 'info',
        dismissible: true,
        title: t('doiFlow.guestBannerTitle'),
        message: t('doiFlow.guestBannerMessage'),
      }),
    },
    t,
  }).catch((error: unknown) => {
    const tabPresent = Boolean(doiTabId && workflowsRef.current.some(wf => wf.id === doiTabId));
    const reason = error instanceof Error && error.message.startsWith('DOI workflow tab')
      ? error.message : error instanceof Error ? error.name : 'UnknownError';
    logError('doi.flow', new Error(`phase=${doiPhase}; reason=${reason}; targetPresent=${tabPresent}`));
    setUploadRequest(null);
    settle('failed');
    toast.error(t('doiFlow.interruptedTitle'), { id: 'doi-flow', message: t('doiFlow.interruptedHint') });
  });
}
