import { useCallback, useRef } from 'react';
import CollabLayer from '../../collab/CollabLayer';
import { templateLinkFillsOpenTab } from '../../components/panels/templateReplace';
import { useDeepLinkJoin } from '../../hooks/collab/useDeepLinkJoin';
import { useOwnedWorkflowHistory } from '../../hooks/workflow/useOwnedWorkflowHistory';
import { useWorkflow } from '../../hooks/workflow/useWorkflow';
import { collabRoom } from '../../state/collabSession';
import type { Workflow } from '../../types';

export type Editor = ReturnType<typeof useWorkflow> & { history: ReturnType<typeof useOwnedWorkflowHistory> };

/**
 * The editor's tabs with the collaboration unit, wired the way App wires them:
 * the unit reads and fills tabs by workflow id, a joined room gets a tab of
 * its own unless the tab on screen is blank and untouched, undo and redo hand
 * their state to the open room. `api.current` is the editor as last rendered.
 */
export function EditorWithRoom({ api }: { api: { current: Editor | null } }) {
  const editor = useWorkflow();
  const latest = useRef(editor);
  latest.current = editor;
  useDeepLinkJoin();
  const history = useOwnedWorkflowHistory({
    owner: 'owner', documentId: editor.activeWorkflow.id!, workflow: editor.activeWorkflow,
    getViewport: () => ({ x: 0, y: 0, scale: 1 }),
    apply: state => {
      collabRoom.current?.onNodesChanged(state.nodes);
      collabRoom.current?.onEdgesChanged(state.edges);
      collabRoom.current?.onGroupsChanged(state.groups);
      collabRoom.current?.onParametersChanged(state.parameters);
      latest.current.updateWorkflow(latest.current.activeIndex, {
        nodes: state.nodes, edges: state.edges, groups: state.groups, parameters: state.parameters,
      });
    },
  });
  api.current = { ...editor, history };
  const getWorkflow = useCallback((id: string) => latest.current.workflows.find(open => open.id === id) ?? null, []);
  const applyRemoteWorkflow = useCallback((id: string, partial: Partial<Workflow>) => {
    const index = latest.current.workflows.findIndex(open => open.id === id);
    if (index >= 0) latest.current.updateWorkflowFromRoom(index, partial);
  }, []);
  const openRoomTab = useCallback((id: string, room: { content?: Workflow; aside: boolean }) => {
    const onScreen = latest.current.activeWorkflow;
    latest.current.openRoomTab(id, {
      ...room, fillActive: templateLinkFillsOpenTab(onScreen, latest.current.dirtyIds.has(onScreen.id ?? '')),
    });
  }, []);
  const openWorkflowCopy = useCallback((copy: Workflow) => {
    latest.current.addWorkflow(copy, { distinctName: true, background: true });
  }, []);
  const openCloudWorkflow = useCallback((id: string) => latest.current.openCloudWorkflow(id), []);
  const setSharedWorkflow = useCallback((id: string | null) => latest.current.setSharedWorkflow(id), []);
  const frameWorkflow = useCallback(() => undefined, []);
  return (
    <CollabLayer
      workflowId={editor.activeWorkflow.id!}
      workflowName={editor.activeWorkflow.name}
      openWorkflowIds={editor.workflows.map(open => open.id).join('\n')}
      getWorkflow={getWorkflow}
      applyRemoteWorkflow={applyRemoteWorkflow}
      openRoomTab={openRoomTab}
      openWorkflowCopy={openWorkflowCopy}
      openCloudWorkflow={openCloudWorkflow}
      setSharedWorkflow={setSharedWorkflow}
      frameWorkflow={frameWorkflow}
    />
  );
}
