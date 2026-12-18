// The open workflow's comments: kept in the workflow (saved with it) and, in a
// collaboration session, handed to its room as they change. The canvas shows
// them on their nodes and the comments panel lists them; both act through the
// handlers here, which keep their identity while the comments are edited.
import { useMemo, useRef } from 'react';
import type { EditorIdentity } from '../../auth/identity';
import { collabRoom } from '../../state/collabSession';
import type { ObjectInfo, Workflow } from '../../types';
import { nodeTitle } from '../../utils/runDisplay';
import { createWorkflowId } from '../../utils/workflowId';
import { locateNode } from '../issues/locateNode';

export type WorkflowComment = NonNullable<Workflow['comments']>[number];

/** What the comments panel shows and does: the open workflow's comments, as this person. */
export interface CommentsHost {
  workflowId: string;
  comments: WorkflowComment[];
  currentUser: EditorIdentity;
  focusNode: (nodeId: string) => void;
  /** The name of a node of the open workflow, or null when it has no such node. */
  nodeName: (nodeId: string) => string | null;
  onAddComment: (content: string, nodeId: string | null, parentId: string | null) => void;
  onResolveComment: (id: string) => void;
  onDeleteComment: (id: string) => void;
}

export interface WorkflowCommentsInput {
  workflow: Workflow;
  currentUser: EditorIdentity;
  objectInfo: ObjectInfo;
  /** An edit of the open tab, made from it as last drawn. */
  edit: (partial: Partial<Workflow>) => void;
}

const NO_COMMENTS: WorkflowComment[] = [];

export function useWorkflowComments({ workflow, currentUser, objectInfo, edit }: WorkflowCommentsInput): CommentsHost {
  const latest = useRef({ workflow, currentUser, objectInfo, edit });
  latest.current = { workflow, currentUser, objectInfo, edit };

  const handlers = useMemo(() => {
    const apply = (next: WorkflowComment[]) => {
      collabRoom.current?.onCommentsChanged(next);
      latest.current.edit({ comments: next });
    };
    const shown = () => latest.current.workflow.comments ?? NO_COMMENTS;
    return {
      onAddComment: (content: string, nodeId: string | null, parentId: string | null) => {
        const { workflow: open, currentUser: user } = latest.current;
        const now = new Date().toISOString();
        apply([...shown(), {
          id: createWorkflowId(),
          workflow_id: open.id ?? '',
          node_id: nodeId,
          parent_id: parentId,
          user_id: user.id,
          user_name: user.name,
          user_color: user.color,
          content,
          resolved: false,
          created_at: now,
          updated_at: now,
          replies: [],
        }]);
      },
      onResolveComment: (id: string) => {
        apply(shown().map(c => (c.id === id ? { ...c, resolved: true, updated_at: new Date().toISOString() } : c)));
      },
      onDeleteComment: (id: string) => {
        apply(shown().filter(c => c.id !== id && c.parent_id !== id));
      },
      nodeName: (nodeId: string) => {
        const { workflow: open, objectInfo: catalog } = latest.current;
        const node = open.nodes.find(candidate => candidate.id === nodeId);
        return node ? nodeTitle(nodeId, { naming: { title: node.ui?.title, type: node.type }, objectInfo: catalog }) : null;
      },
      focusNode: (nodeId: string) => { void locateNode({ nodeId }); },
    };
  }, []);

  const comments = workflow.comments ?? NO_COMMENTS;
  const workflowId = workflow.id ?? '';
  return useMemo(
    () => ({ ...handlers, workflowId, comments, currentUser }),
    [handlers, workflowId, comments, currentUser],
  );
}
