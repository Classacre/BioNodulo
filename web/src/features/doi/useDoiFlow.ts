// The DOI link (/build?doi=<identifier>): the hosted editor builds the workflow
// a paper suggests in a tab of its own, live. The link is read when the editor
// starts; the flow itself (doi/doiFlow.ts, with dagre) is loaded only when a
// link asks for it, once the catalogue, the configuration and the restored
// cloud tabs are there.
import { useEffect, useRef, useState } from 'react';
import type { TFunction } from 'i18next';
import { cloudWriteContext, createCloudWorkflow } from '../../api/website';
import type { WorkflowCanvasRef } from '../../components/canvas/canvasModel';
import { EMPTY_DOI_TELEMETRY, type DoiTelemetry } from '../../components/layout/status-island/DoiTelemetryPanel';
import type { DoiUploadRequest } from '../../doi/doiFlow';
import type { CloudConfig } from '../../state/appAtoms';
import { logError } from '../../state/logging';
import { toast } from '../../state/notifications';
import type { ObjectInfo, Workflow } from '../../types';
import type { OpenWorkflow } from '../workflow/openWorkflow';
import { createWorkflowId } from '../../utils/workflowId';

/** Takes ?doi= out of the address, leaving from-doi= to show and share, so a reload does not build it again. */
function takeDoiLink(): string | null {
  const params = new URLSearchParams(window.location.search);
  const doi = params.get('doi');
  if (!doi) return null;
  params.delete('doi');
  params.set('from-doi', doi);
  window.history.replaceState(null, '', `${window.location.pathname}?${params}${window.location.hash}`);
  return doi;
}

function emptyWorkflow(name: string): Workflow {
  return {
    id: createWorkflowId(), version: '2.0', app: 'bionodulo', name, description: '',
    nodes: [], edges: [], groups: [], outputs: {}, parameters: [],
  };
}

export interface DoiFlowHost {
  /** The flow starts in the hosted editor once these are true. */
  editorMode: boolean;
  configResolved: boolean;
  catalogueLoaded: boolean;
  cloudRestored: boolean;
  objectInfo: ObjectInfo;
  signedIn: boolean;
  cloudConfig: CloudConfig | null;
  /** The open tabs as they are now, also between renders. */
  workflowsRef: { current: readonly OpenWorkflow[] };
  addWorkflow: (workflow: Workflow) => string;
  addCloudWorkflow: (workflow: Workflow) => void;
  setWorkflow: (index: number, updater: (workflow: Workflow) => Workflow) => void;
  updateWorkflow: (index: number, partial: Partial<Workflow>) => void;
  saveCloudWorkflowNow: (workflow: OpenWorkflow) => Promise<unknown>;
  canvasRef: { current: Pick<WorkflowCanvasRef, 'frameWorkflow'> | null };
  t: TFunction;
}

/** What the shell shows of a running DOI flow: the upload overlay it asks for, and its lines in the status island. */
export interface DoiFlowView {
  uploadRequest: DoiUploadRequest | null;
  telemetry: DoiTelemetry;
}

export function useDoiFlow(host: DoiFlowHost): DoiFlowView {
  const pendingDoiRef = useRef<string | null>(null);
  const [uploadRequest, setUploadRequest] = useState<DoiUploadRequest | null>(null);
  const [telemetry, setTelemetry] = useState<DoiTelemetry>(EMPTY_DOI_TELEMETRY);
  const latest = useRef(host);
  latest.current = host;
  const { editorMode, configResolved, catalogueLoaded, cloudRestored } = host;

  // Read once at mount; a second run finds the link already taken and keeps it.
  useEffect(() => {
    const doi = takeDoiLink();
    if (doi) pendingDoiRef.current = doi;
  }, []);

  useEffect(() => {
    const doi = pendingDoiRef.current;
    if (!doi || !editorMode || !configResolved || !catalogueLoaded) return;
    // The website identity arrives after /api/config. A null authUser here
    // does not mean guest: cloud restoration can still be replacing tabs.
    if (!cloudRestored) return;
    pendingDoiRef.current = null;
    const {
      objectInfo, signedIn, cloudConfig, workflowsRef, addWorkflow, addCloudWorkflow, setWorkflow, updateWorkflow,
      saveCloudWorkflowNow, canvasRef, t,
    } = latest.current;
    setTelemetry({ ...EMPTY_DOI_TELEMETRY, startedAt: Date.now() });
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
    // Only a ?doi= link needs the flow, so it is loaded then, not at start.
    void import('../../doi/doiFlow').then(({ runDoiFlow }) => runDoiFlow(doi, {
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
    })).catch((error: unknown) => {
      const tabPresent = Boolean(doiTabId && workflowsRef.current.some(wf => wf.id === doiTabId));
      const reason = error instanceof Error && error.message.startsWith('DOI workflow tab')
        ? error.message : error instanceof Error ? error.name : 'UnknownError';
      logError('doi.flow', new Error(`phase=${doiPhase}; reason=${reason}; targetPresent=${tabPresent}`));
      setUploadRequest(null);
      settle('failed');
      toast.error(t('doiFlow.interruptedTitle'), { id: 'doi-flow', message: t('doiFlow.interruptedHint') });
    });
  }, [editorMode, configResolved, catalogueLoaded, cloudRestored]);

  return { uploadRequest, telemetry };
}
