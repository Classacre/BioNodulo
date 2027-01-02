// The editor inside an MCP host (an AI app that embeds the hosted editor). The
// host asks to open a team, a workflow or a cloud run; the editor opens the
// real cloud tabs and follows the run, and tells the host a redacted view of
// the workflow on screen. The conversation owns AI inference; the editor owns
// edits. Outside an MCP host every part of this is idle.
import { useEffect, useMemo, useRef, useState } from 'react';
import { useSetAtom } from 'jotai';
import type { TFunction } from 'i18next';
import { getCloudRunForPolling } from '../../api/website';
import { record } from '../../mcp/hostUtils';
import { getMcpRuntime } from '../../mcp/runtime';
import { cloudConfigAtom, requestedWorkflowIdAtom } from '../../state/appAtoms';
import { logError } from '../../state/logging';
import { toast } from '../../state/notifications';
import { addRun } from '../../state/runs';
import type { Workflow } from '../../types';
import { mapCloudRunStatus } from '../../utils/cloudRunStatus';
import type { CloudRunMonitor } from '../cloudRuns/useCloudRunMonitor';
import { setRunsDrawerOpen } from '../layout/layoutActions';
import { useConversationRuns } from './useConversationRuns';

/** A cloud run the host asked to see. Each ask is an object of its own, also when it names the same run again. */
interface HostRunRequest {
  id: string;
  workflowId?: string;
}

export interface McpHostBridgeInput {
  activeWorkflow: Workflow;
  /** The cloud tabs are restored: the host's first request waits for them. */
  cloudRestored: boolean;
  /** Tabs with a cloud save on its way; a team switch waits until there are none. */
  cloudSaveStates: Record<string, unknown>;
  teamId: string | undefined;
  openCloudWorkflow: (id: string) => Promise<boolean>;
  cloudRuns: Pick<CloudRunMonitor, 'poll' | 'learnSource' | 'startedElsewhere' | 'follow'>;
  t: TFunction;
}

/** What the shell offers the host: full screen, when the host can give it. */
export interface McpHostBridge {
  onHostFullscreen?: () => void;
  /** Takes in the runs the conversation started (useConversationRuns); undefined outside an MCP host. */
  readRuns?: () => Promise<boolean>;
}

export function useMcpHostBridge({
  activeWorkflow, cloudRestored, cloudSaveStates, teamId, openCloudWorkflow, cloudRuns, t,
}: McpHostBridgeInput): McpHostBridge {
  const mcp = getMcpRuntime();
  const readRuns = useConversationRuns({ activeWorkflow, teamId, openCloudWorkflow, cloudRuns, t });
  const setCloudRuntimeConfig = useSetAtom(cloudConfigAtom);
  const setRequestedWorkflowId = useSetAtom(requestedWorkflowIdAtom);
  const [hostRun, setHostRun] = useState<HostRunRequest>();
  // The runs being followed, and the requests already acted on: a run that
  // could not be read is tried once per request, not on every render.
  const monitoredHostRuns = useRef(new Set<string>());
  const actedOn = useRef(new WeakSet<HostRunRequest>());
  const handledHostOpen = useRef<unknown>(undefined);
  const hostSaveStates = useRef(cloudSaveStates);
  hostSaveStates.current = cloudSaveStates;

  useEffect(() => {
    if (!mcp || !cloudRestored) return;
    return mcp.onOpen(context => {
      if (context === handledHostOpen.current) return;
      handledHostOpen.current = context;
      void (async () => {
        if (context.team_id && context.team_id !== mcp.teamId) {
          if (Object.keys(hostSaveStates.current).length) throw new Error(t('mcpHost.saveBeforeSwitchingTeams'));
          setCloudRuntimeConfig(await mcp.selectTeam(context.team_id));
          setRequestedWorkflowId(context.workflow_id || null);
          if (context.run_id) setHostRun({ id: context.run_id, workflowId: context.workflow_id });
          return;
        }
        if (context.workflow_id && !await openCloudWorkflow(context.workflow_id)) {
          throw new Error(t('mcpHost.workflowOpenFailed'));
        }
        if (context.run_id) setHostRun({ id: context.run_id, workflowId: context.workflow_id });
      })().catch(error => toast.error(t('mcpHost.openRequestFailed'), { message: error instanceof Error ? error.message : String(error) }));
    });
  }, [mcp, cloudRestored, openCloudWorkflow, setCloudRuntimeConfig, setRequestedWorkflowId, t]);

  const saveStatesOfActive = Boolean(cloudSaveStates[activeWorkflow.id || '']);
  useEffect(() => {
    if (!mcp) return;
    const timer = window.setTimeout(() => {
      // The masking rule loads on first use: only an MCP host page needs it.
      void import('../../mcp/context').then(({ contextDraft }) => mcp.host.context(record(contextDraft({
        workflow: activeWorkflow, team_id: mcp.teamId, run_id: hostRun?.id, save_pending: saveStatesOfActive,
      })))).catch(error => {
        logError('mcp.context', error);
      });
    }, 350);
    return () => window.clearTimeout(timer);
  }, [mcp, activeWorkflow, hostRun?.id, saveStatesOfActive]);

  const activeWorkflowId = activeWorkflow.id;
  useEffect(() => {
    if (!hostRun || actedOn.current.has(hostRun) || monitoredHostRuns.current.has(hostRun.id)) return;
    if (hostRun.workflowId && activeWorkflowId !== hostRun.workflowId) return;
    actedOn.current.add(hostRun);
    monitoredHostRuns.current.add(hostRun.id);
    // A run that cannot be read, whatever the reason, is reported once. Where
    // each step got to is read by the monitor that follows it from here on.
    void getCloudRunForPolling(hostRun.id, new AbortController().signal, 'none').catch(() => null).then(snapshot => {
      if (!snapshot) {
        monitoredHostRuns.current.delete(hostRun.id);
        toast.error(t('mcpHost.cloudRunLoadFailed'));
        return;
      }
      if (snapshot.workflowId && snapshot.workflowId !== activeWorkflowId) {
        monitoredHostRuns.current.delete(hostRun.id);
        const workflowId = snapshot.workflowId;
        void openCloudWorkflow(workflowId).then(opened => {
          if (!opened) throw new Error(t('mcpHost.workflowOpenFailed'));
          setHostRun({ id: hostRun.id, workflowId });
        })
          .catch(error => toast.error(t('mcpHost.runWorkflowOpenFailed'), { message: String(error) }));
        return;
      }
      const immutableContext = snapshot.workflowContext ?? null;
      const workflowName = immutableContext?.workflowName || '';
      addRun({ run_id: hostRun.id, status: mapCloudRunStatus(snapshot.status),
        workflow_id: snapshot.workflowId || hostRun.workflowId,
        workflow_name: workflowName, start_time: snapshot.createdAt || new Date().toISOString(),
        execution_plan: immutableContext?.executionNodeIds ?? [], cloud_workflow_context: immutableContext,
        node_statuses: [], node_outputs: {}, previews: {}, artifacts: {}, options: { cloud: true },
      });
      // The host asked to see this run, so it is shown whatever its state.
      setRunsDrawerOpen(true);
      cloudRuns.poll(hostRun.id, { workflow_id: snapshot.workflowId || hostRun.workflowId, workflow_name: workflowName });
      cloudRuns.learnSource(snapshot);
    });
  }, [hostRun, activeWorkflowId, cloudRuns, openCloudWorkflow, t]);

  const host = mcp?.host;
  const canFullscreen = Boolean(host?.canFullscreen?.() && host.fullscreen);
  // One function for as long as the host can give full screen, so the top bar is not drawn again for it.
  const onHostFullscreen = useMemo(() => (canFullscreen && host?.fullscreen
    ? () => { void host.fullscreen!().catch(error => toast.error(t('mcpHost.fullScreenFailed'), { message: String(error) })); }
    : undefined), [canFullscreen, host, t]);
  return { onHostFullscreen, readRuns: mcp && readRuns };
}
