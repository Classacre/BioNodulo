import { useCallback, useRef } from 'react';
import CollabLayer from '../../collab/CollabLayer';
import { useDeepLinkJoin } from '../../hooks/collab/useDeepLinkJoin';
import { useOwnedWorkflowHistory } from '../../hooks/workflow/useOwnedWorkflowHistory';
import { useWorkflow } from '../../hooks/workflow/useWorkflow';
import { collabRoom } from '../../state/collabSession';

export type Editor = ReturnType<typeof useWorkflow> & { history: ReturnType<typeof useOwnedWorkflowHistory> };

/**
 * The editor's tabs with the collaboration unit, wired the way App wires them:
 * the unit is handed the tabs, to find a room's tab by workflow id and to
 * give a joined room one, and undo and redo hand their state to the open room.
 * `api.current` is the editor as last rendered.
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
  const getTabs = useCallback(() => ({
    workflows: latest.current.workflows, activeIndex: latest.current.activeIndex, unsaved: latest.current.dirtyIds,
  }), []);
  const openCloudWorkflow = useCallback((id: string) => latest.current.openCloudWorkflow(id), []);
  const setSharedWorkflow = useCallback((id: string | null) => latest.current.setSharedWorkflow(id), []);
  const frameWorkflow = useCallback(() => undefined, []);
  return (
    <CollabLayer
      workflowId={editor.activeWorkflow.id!}
      workflowName={editor.activeWorkflow.name}
      openWorkflowIds={editor.workflows.map(open => open.id).join('\n')}
      getTabs={getTabs}
      updateTab={editor.updateWorkflow}
      applyRemoteTab={editor.updateWorkflowFromRoom}
      addTab={editor.addTab}
      showTab={editor.setActiveIndex}
      openCloudWorkflow={openCloudWorkflow}
      setSharedWorkflow={setSharedWorkflow}
      frameWorkflow={frameWorkflow}
    />
  );
}
