// What a ?doi= link does (useDoiFlow.ts): runs the flow of doi/doiFlow.ts in a
// tab of its own, and says in the status island and in messages how far it is.
import type { Dispatch, SetStateAction } from 'react';
import { cloudWriteContext, createCloudWorkflow } from '../../api/website';
import type { DoiTelemetry } from '../../components/layout/status-island/DoiTelemetryPanel';
import { runDoiFlow, type DoiUploadRequest } from '../../doi/doiFlow';
import { agreeToPaperCost, agreeToUploadCost } from '../../doi/paperCost';
import '../../i18n/locales/en-surfaces/doiFlow';
import { logError } from '../../state/logging';
import { toast } from '../../state/notifications';
import type { Workflow } from '../../types';
import { createWorkflowId } from '../../utils/workflowId';
import { saveMarks } from '../auditLog/saveMarks';
import { workflowDocuments } from '../workflow/documents';
import type { DoiFlowHost } from './useDoiFlow';

function emptyWorkflow(name: string): Workflow {
  return {
    id: createWorkflowId(), version: '2.0', app: 'bionodulo', name, description: '',
    nodes: [], edges: [], outputs: {}, parameters: [],
  };
}

/** Puts ?doi= back into the address, so that the reload the person is asked for reads the paper again. */
function restoreDoiLink(doi: string): void {
  const url = new URL(window.location.href);
  url.searchParams.delete('from-doi');
  url.searchParams.set('doi', doi);
  window.history.replaceState(null, '', url);
}

/** How long a tab waits for an account that is being read anew. */
const ACCOUNT_WAIT_MS = 15_000;

/** `hostRef` holds the host as it is now: the account, and the queue that saves for it, can be new ones after a question to the person. */
export function followDoiLink(doi: string, hostRef: { readonly current: DoiFlowHost }, { setTelemetry, setUploadRequest }: {
  setTelemetry: Dispatch<SetStateAction<DoiTelemetry>>;
  setUploadRequest: (request: DoiUploadRequest | null) => void;
}): void {
  const { objectInfo, workflowsRef, addWorkflow, setWorkflow, updateWorkflow, canvasRef, t } = hostRef.current;
  let doiTabId: string | undefined;
  let doiCloudTabId: string | undefined;
  let doiPhase = 'starting';
  /** The tab under the id it has by now: a guest's work gets a row, and its id, when the guest signs in meanwhile. */
  const tabId = () => doiTabId && workflowDocuments.currentId(doiTabId);
  const targetIndex = () => {
    const id = tabId();
    if (!id) throw new Error('DOI workflow tab is unavailable');
    const index = workflowsRef.current.findIndex(wf => wf.id === id);
    if (index < 0) throw new Error('DOI workflow tab was closed');
    return index;
  };
  const settle = (result: DoiTelemetry['result']) => setTelemetry(prev => ({ ...prev, active: false, result }));
  void runDoiFlow(doi, {
    objectInfo,
    // The flow starts once it is settled whether there is an account.
    signedIn: Boolean(hostRef.current.cloudConfig?.user),
    agreeToCost: async (paper) => {
      doiPhase = 'asking';
      const terms = await agreeToPaperCost(paper, { signedIn: hostRef.current.signedIn, t });
      // A session that is renewed meanwhile takes the account away for a moment: a tab made then would be nobody's.
      for (let waited = 0; terms && !hostRef.current.cloudRestored && waited < ACCOUNT_WAIT_MS; waited += 100) {
        await new Promise(resolve => setTimeout(resolve, 100));
      }
      // The time the person took to answer is none of the model's.
      if (terms) setTelemetry(prev => ({ ...prev, startedAt: Date.now() }));
      return terms;
    },
    agreeToUploadCost: paper => agreeToUploadCost(paper, { signedIn: hostRef.current.signedIn, t }),
    restoreLink: () => restoreDoiLink(doi),
    createCloudTab: async (name) => {
      doiPhase = 'creating-cloud-tab';
      try {
        const { cloudConfig, addCloudWorkflow } = hostRef.current;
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
    noteAssistant: () => {
      const id = tabId();
      if (id) saveMarks.note(id, 'assistant');
    },
    persistWorkflow: async () => {
      doiPhase = 'saving';
      const target = workflowsRef.current[targetIndex()];
      if (!doiCloudTabId) return;
      if (!target || target.id !== doiCloudTabId) throw new Error('DOI workflow tab is unavailable');
      await hostRef.current.saveCloudWorkflowNow(target);
    },
    frameWorkflow: () => {
      const id = tabId();
      if (id) canvasRef.current?.frameWorkflow(id);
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
      // Clerk can know the person before the website has said who it is.
      guestBanner: () => hostRef.current.signedIn || toast.show({
        id: 'doi-guest-banner',
        tone: 'info',
        dismissible: true,
        title: t('doiFlow.guestBannerTitle'),
        message: t('doiFlow.guestBannerMessage'),
      }),
    },
    t,
  }).catch((error: unknown) => {
    const tabPresent = workflowsRef.current.some(wf => wf.id === tabId());
    const reason = error instanceof Error && error.message.startsWith('DOI workflow tab')
      ? error.message : error instanceof Error ? error.name : 'UnknownError';
    logError('doi.flow', new Error(`phase=${doiPhase}; reason=${reason}; targetPresent=${tabPresent}`));
    setUploadRequest(null);
    settle('failed');
    toast.error(t('doiFlow.interruptedTitle'), { id: 'doi-flow', message: t('doiFlow.interruptedHint') });
  });
}
