import { useAtom, useSetAtom } from 'jotai';
import ConsolePanelSlot from '../layout/ConsolePanelSlot';
import {
  ShareDialog,
  CommentsPanel,
  VersionHistory,
  AuditLog,
} from '../../collab';
import {
  showShareDialogAtom,
  showCommentsAtom,
  showVersionsAtom,
  showAuditAtom,
  selectedNodeIdAtom,
} from '../../state/uiAtoms';
import { useRestoreVersion } from '../../features/modals/useRestoreVersion';
import type { Workflow } from '../../types';
import type { Comment } from '../../collab';

/** What the collaboration dialogs and panels need from the shell. */
export interface CollabModalContext {
  consoleExclusive: boolean;
  activeWorkflowId: string;
  activeWorkflowRef: React.RefObject<Workflow>;
  updateWorkflow: (next: Workflow) => void;
  bridgeRef: React.RefObject<import('../../collab').WorkflowYjsBridge | null>;
  focusNode: (nodeId: string) => void;
  currentUser: { id: string; name: string; color: string };
  collabEnabled: boolean;
  collabInviteToken: string | null;
  collabShareLink: string;
  onCreateCollabSession: () => Promise<void>;
  publishCollabWorkflowSnapshot: (wf: Workflow) => Promise<void>;
  comments: Comment[];
  onAddComment: (content: string, nodeId: string | null, parentId: string | null) => void;
  onResolveComment: (id: string) => void;
  onDeleteComment: (id: string) => void;
}

/** The collaboration dialogs and the comments panel; every other modal is opened through the modal registry. */
export function CollabModals({ ctx }: { ctx: CollabModalContext }) {
  const [showShareDialog, setShowShareDialog] = useAtom(showShareDialogAtom);
  const [showComments, setShowComments] = useAtom(showCommentsAtom);
  const [showVersions, setShowVersions] = useAtom(showVersionsAtom);
  const [showAudit, setShowAudit] = useAtom(showAuditAtom);
  const setSelectedNodeId = useSetAtom(selectedNodeIdAtom);
  const restoreVersion = useRestoreVersion({
    workflowRef: ctx.activeWorkflowRef,
    workflowId: ctx.activeWorkflowId,
    bridgeRef: ctx.bridgeRef,
    updateWorkflow: ctx.updateWorkflow,
    publishSnapshot: ctx.publishCollabWorkflowSnapshot,
  });

  return (
    <>
      <ShareDialog
        workflowId={ctx.activeWorkflowId}
        isOpen={showShareDialog}
        onClose={() => setShowShareDialog(false)}
        collabEnabled={ctx.collabEnabled}
        inviteToken={ctx.collabInviteToken}
        shareLink={ctx.collabShareLink}
        onCreateRoom={ctx.onCreateCollabSession}
      />

      <ConsolePanelSlot suspended={ctx.consoleExclusive}>
        <CommentsPanel
          workflowId={ctx.activeWorkflowId}
          comments={ctx.comments}
          currentUser={ctx.currentUser}
          isOpen={showComments}
          onClose={() => setShowComments(false)}
          onFocusNode={(nodeId) => {
            setSelectedNodeId(nodeId);
            ctx.focusNode(nodeId);
          }}
          onAddComment={ctx.onAddComment}
          onResolveComment={ctx.onResolveComment}
          onDeleteComment={ctx.onDeleteComment}
        />
      </ConsolePanelSlot>
      <VersionHistory
        workflowId={ctx.activeWorkflowId}
        isOpen={showVersions}
        onClose={() => setShowVersions(false)}
        onRestore={restoreVersion}
      />
      <AuditLog
        workflowId={ctx.activeWorkflowId}
        isOpen={showAudit}
        onClose={() => setShowAudit(false)}
      />
    </>
  );
}
