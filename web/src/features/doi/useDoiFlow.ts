// The DOI link (/build?doi=<identifier>): the hosted editor builds the workflow
// a paper suggests in a tab of its own, live. The link is read when the editor
// starts; the flow itself (followDoiLink.ts) is loaded only when a link asks
// for it, once the catalogue, the configuration and the restored
// cloud tabs are there.
import { useEffect, useRef, useState } from 'react';
import type { TFunction } from 'i18next';
import type { WorkflowCanvasRef } from '../../components/canvas/canvasModel';
import { EMPTY_DOI_TELEMETRY, type DoiTelemetry } from '../../components/layout/status-island/DoiTelemetryPanel';
import type { DoiUploadRequest } from '../../doi/doiFlow';
import type { CloudConfig } from '../../state/appAtoms';
import { logError } from '../../state/logging';
import type { ObjectInfo, Workflow } from '../../types';
import type { OpenWorkflow } from '../workflow/openWorkflow';
import { notifyCodeLoadFailure } from '../../utils/codeLoadNotice';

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

export interface DoiFlowHost {
  /** The flow starts in the hosted editor once these are true. */
  editorMode: boolean;
  configResolved: boolean;
  catalogueLoaded: boolean;
  /** The cloud tabs are restored, or nobody is signed in who could have any. */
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
    // That nobody is signed in is settled by useCloudConfig.
    if (!cloudRestored) return;
    pendingDoiRef.current = null;
    setTelemetry({ ...EMPTY_DOI_TELEMETRY, startedAt: Date.now() });
    import('./followDoiLink').then(({ followDoiLink }) => followDoiLink(doi, latest, { setTelemetry, setUploadRequest }))
      .catch((error: unknown) => {
        logError('doi.load', error);
        setTelemetry(EMPTY_DOI_TELEMETRY);
        notifyCodeLoadFailure(error);
      });
  }, [editorMode, configResolved, catalogueLoaded, cloudRestored]);

  return { uploadRequest, telemetry };
}
