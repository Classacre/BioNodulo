import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import { apiGet, apiPost, apiDelete } from '../api/client';
import { collabHostOf } from '../api/remoteBase';
import { useEditorIdentity } from '../auth/identity';
import { toast } from '../components/ui';
import Dialog from '../components/ui/Dialog';
import { logError } from '../state/logging';
import { collabPresenceAtom, collabSessionAtom, requestCollab, useCollabShare } from '../state/collabSession';
import { nodeCatalogAtom, openWorkflowAtom } from '../state/openTab';
import { useRoster } from './awarenessStore';
import { COLLAB_TRANSPORT } from './config';
import { linkEndDay } from './cloudInvite';
import { passwordsInLink } from './passwordsInLink';
import TeamShareLinks from './TeamShareLinks';
import '../i18n/locales/en-surfaces/collab';

interface ShareDialogProps {
  workflowId: string | null;
  isOpen: boolean;
  onClose: () => void;
}

interface ShareEntry {
  id: string;
  user_id: string;
  role: 'owner' | 'editor' | 'viewer';
  name?: string;
}

function isLocalShareLink(link: string): boolean {
  if (!link) return false;
  try {
    const host = new URL(link).hostname.toLowerCase();
    return host === 'localhost' || host === '127.0.0.1' || host === '0.0.0.0' || host === '::1';
  } catch {
    return false;
  }
}

const ShareDialog: React.FC<ShareDialogProps> = ({
  workflowId,
  isOpen,
  onClose,
}) => {
  const { t, i18n } = useTranslation();
  const { enabled: collabEnabled, shareLink: roomLink, linkCreated } = useCollabShare(workflowId ?? '');
  const { status, cloudLink } = useAtomValue(collabSessionAtom);
  const creatingLink = status === 'joining';
  // Sharing with a named user is kept by the app's own backend; the cloud
  // room is shared with the team, and with anyone else through its link.
  const userShares = COLLAB_TRANSPORT === 'local';
  const [userId, setUserId] = useState('');
  const [role, setRole] = useState<'editor' | 'viewer'>('editor');
  const [shares, setShares] = useState<ShareEntry[]>([]);
  const [loading, setLoading] = useState(false);

  const refreshShares = useCallback(async (id: string) => {
    try {
      const data = await apiGet<{ shares?: ShareEntry[] }>(`/api/collab/shares/${id}`, { collabHost: collabHostOf(id) });
      setShares(Array.isArray(data.shares) ? data.shares : []);
    } catch (err) {
      logError('collab.shareDialog.refresh', err);
      setShares([]);
    }
  }, []);

  useEffect(() => {
    if (!isOpen || !workflowId || !userShares) return;
    setLoading(true);
    refreshShares(workflowId).finally(() => setLoading(false));
  }, [isOpen, workflowId, refreshShares, userShares]);

  const handleShare = useCallback(async () => {
    if (!workflowId || !userId.trim()) return;
    try {
      await apiPost('/api/collab/share', { workflow_id: workflowId, user_id: userId.trim(), role }, { collabHost: collabHostOf(workflowId) });
      setUserId('');
      await refreshShares(workflowId);
    } catch (err) {
      logError('collab.shareDialog.create', err);
    }
  }, [workflowId, userId, role, refreshShares]);

  const handleRevoke = useCallback(async (shareId: string) => {
    if (!workflowId || !shareId) return;
    try {
      await apiDelete(`/api/collab/share/${shareId}`, { collabHost: collabHostOf(workflowId) });
      setShares(prev => prev.filter(s => s.id !== shareId));
    } catch (err) {
      logError('collab.shareDialog.revoke', err);
    }
  }, [workflowId]);

  // A share names a person by their id; their name is known while they are in
  // a session with this person (or is this person's own).
  const presence = useAtomValue(collabPresenceAtom);
  const roster = useRoster();
  const me = useEditorIdentity(workflowId);
  const names = useMemo(() => new Map<string, string>([
    ...presence.map((person): [string, string] => [person.user_id, person.name]),
    ...roster.map((person): [string, string] => [person.userId, person.name]),
    [me.id, me.name],
  ]), [presence, roster, me]);
  const nameOf = (share: ShareEntry) => share.name || names.get(share.user_id)
    || t('collab.sharePersonNotHere', { id: share.user_id.slice(0, 10) });

  /** What there is to know about the link on screen, or about making one. */
  const linkHint = () => {
    if (userShares) return t(isLocalShareLink(roomLink) ? 'collab.localLinkWarning' : 'collab.temporaryLinkHint');
    const end = linkCreated ? cloudLink?.expiresAt : undefined;
    if (end) return t('collab.cloudLinkHint', { date: linkEndDay(end) });
    return linkCreated ? t('collab.cloudLinkHintNoEnd') : null;
  };
  const workflow = useAtomValue(openWorkflowAtom);
  const objectInfo = useAtomValue(nodeCatalogAtom);
  const passwords = useMemo(
    () => (workflow && workflow.id === workflowId ? passwordsInLink(workflow, objectInfo) : null),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the sentence is in the language on screen
    [workflow, workflowId, objectInfo, i18n.language],
  );

  const handleCreateLink = useCallback(() => requestCollab({ type: 'create' }), []);

  const handleCopyLink = useCallback(async () => {
    if (!roomLink) return;
    try {
      if (!navigator.clipboard) throw new Error('Clipboard unavailable');
      await navigator.clipboard.writeText(roomLink);
      toast.success(t('collab.linkCopied'));
    } catch {
      toast.info(t('collab.copyLinkFallback'));
    }
  }, [roomLink, t]);

  if (!isOpen) return null;

  return (
    <Dialog
      title={t('collab.shareDialogTitle')}
      onClose={onClose}
      size="sm"
      maxHeight="90vh"
      className="share-dialog"
      footer={<button type="button" className="btn btn-sm" onClick={onClose}>{t('common.close')}</button>}
    >
      {userShares && !collabEnabled && <div className="share-notice">{t('collab.shareOfflineNotice')}</div>}

      {passwords && <div className="share-notice" role="note">{passwords}</div>}

      {userShares && (
        <div className="share-invite-row">
          <input
            type="text"
            className="text-input"
            aria-label={t('collab.userIdOrEmailPlaceholder')}
            placeholder={t('collab.userIdOrEmailPlaceholder')}
            value={userId}
            onChange={e => setUserId(e.target.value)}
            disabled={!collabEnabled}
          />
          <select
            className="select-input"
            aria-label={t('collab.shareRoleLabel')}
            value={role}
            onChange={e => setRole(e.target.value as 'editor' | 'viewer')}
            disabled={!collabEnabled}
          >
            <option value="editor">{t('collab.shareRoleEditor')}</option>
            <option value="viewer">{t('collab.shareRoleViewer')}</option>
          </select>
          <button type="button" className="btn btn-primary btn-sm" onClick={handleShare} disabled={!collabEnabled || !userId.trim()}>
            {t('collab.invite')}
          </button>
        </div>
      )}

      <div className="share-section">
        <div className="share-section-head">
          <div className="share-section-title">{t('collab.roomLink')}</div>
          {linkCreated ? (
            <button className="btn btn-sm" type="button" onClick={handleCopyLink}>{t('common.copy')}</button>
          ) : (
            <button className="btn btn-primary btn-sm" type="button" onClick={handleCreateLink} disabled={creatingLink}>
              {creatingLink ? t('collab.creatingLink') : t('collab.createLink')}
            </button>
          )}
        </div>
        <div className="share-link">{linkCreated ? roomLink : t(userShares ? 'collab.createShareLinkHint' : 'collab.createCloudLinkHint')}</div>
        <div className="share-hint">{linkHint()}</div>
      </div>

      {!userShares && workflowId && <TeamShareLinks key={workflowId} workflowId={workflowId} />}

      {userShares && <div className="share-section-title">{t('collab.sharedWith')}</div>}
      {!userShares ? null : loading ? (
        <div className="share-hint">{t('common.loading')}</div>
      ) : shares.length === 0 ? (
        <div className="share-hint">{t('collab.noSharesYet')}</div>
      ) : (
        <div className="share-list">
          {shares.map(s => (
            <div key={s.id} className="share-entry">
              <span className="share-name" title={s.user_id}>
                {nameOf(s)}{me.id === s.user_id ? ` ${t('collab.userListYouSuffix')}` : ''}
              </span>
              <span className="share-role" data-role={s.role}>
                {s.role === 'owner' ? t('collab.role.owner') : s.role === 'editor' ? t('collab.shareRoleEditor') : t('collab.shareRoleViewer')}
              </span>
              {/* The person who opened the room is listed too; their access is not a share to take back. */}
              {s.role !== 'owner' && (
                <button type="button" className="btn btn-xs is-danger" onClick={() => handleRevoke(s.id)}>
                  {t('collab.revoke')}
                </button>
              )}
            </div>
          ))}
        </div>
      )}
    </Dialog>
  );
};

export default ShareDialog;
