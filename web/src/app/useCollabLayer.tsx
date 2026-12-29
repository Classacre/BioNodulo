// The collaboration unit, mounted once collaboration is wanted (a share, an
// invite, a room link) and loaded on first use. It is tied to the tabs: a room
// finds its tab by workflow id, never by what is on screen, and hands what it
// holds to that tab.
import { useCallback, type ComponentProps, type ReactNode, type RefObject } from 'react';
import { useTranslation } from 'react-i18next';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import { LazySurface } from '../components/layout/ErrorBoundary';
import { useCollabUnit, useCollabWanted } from '../state/collabSession';
import type { OpenWorkflow } from '../features/workflow/openWorkflow';
import type { TabsNow } from './useTabsNow';

type CollabLayerProps = ComponentProps<ReturnType<typeof useCollabUnit>['Unit']>;

export interface CollabLayerHost {
  workflow: OpenWorkflow;
  workflows: readonly OpenWorkflow[];
  tabsNow: TabsNow;
  tabs: Pick<CollabLayerProps, 'updateTab' | 'applyRemoteTab' | 'addTab' | 'showTab' | 'openCloudWorkflow' | 'setSharedWorkflow'>;
  canvasRef: RefObject<WorkflowCanvasRef | null>;
  /** The account sign-in of the hosted editor, when it is configured. */
  accountSignIn?: () => void;
}

export function useCollabLayer({ workflow, workflows, tabsNow, tabs, canvasRef, accountSignIn }: CollabLayerHost): ReactNode {
  const { t } = useTranslation();
  const wanted = useCollabWanted();
  const { Unit: CollabLayer, dismiss } = useCollabUnit();
  // A shared workflow that fills an empty tab is framed once its nodes are
  // measured; the canvas leaves an empty tab at 100 % and never fits on a
  // local first node.
  const frameWorkflow = useCallback((workflowId: string) => {
    canvasRef.current?.frameWorkflow(workflowId);
  }, [canvasRef]);
  if (!wanted) return null;
  return (
    <LazySurface name={t('settings.section.collaboration')} onClose={dismiss}>
      <CollabLayer
        workflowId={workflow.id}
        workflowName={workflow.name}
        openWorkflowIds={workflows.map(open => open.id).join('\n')}
        getTabs={tabsNow.getTabs}
        {...tabs}
        frameWorkflow={frameWorkflow}
        accountSignIn={accountSignIn}
      />
    </LazySurface>
  );
}
