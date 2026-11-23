import { useAtom } from 'jotai';
import {
  ShareDialog,
  VersionHistory,
  AuditLog,
} from '../../collab';
import {
  showShareDialogAtom,
  showVersionsAtom,
  showAuditAtom,
} from '../../state/uiAtoms';
import { useRestoreVersion } from '../../features/modals/useRestoreVersion';
import type { Workflow } from '../../types';
import type { Comment } from '../../collab';

/** What the collaboration dialogs and the comments panel need from the shell. */
export interface CollabModalContext {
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

/** The collaboration dialogs. Every other modal is opened through the modal registry; the comments sit in the shell's right dock. */
export function CollabModals({ ctx }: { ctx: CollabModalContext }) {
  const [showShareDialog, setShowShareDialog] = useAtom(showShareDialogAtom);
  const [showVersions, setShowVersions] = useAtom(showVersionsAtom);
  const [showAudit, setShowAudit] = useAtom(showAuditAtom);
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
