import { useCallback, useEffect, useMemo, useState, type CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';
import Icon from '../components/ui/Icon';
import { textColorOn } from '../utils/typeColors';
import { COLLAB_TRANSPORT } from './config';
import type { CollabRole, LivePresenceUser } from './types';
import { apiDelete, apiGet, apiPost } from '../api/client';
import { collabHostOf, collabToken, getCollabHost } from '../api/remoteBase';
import { logError } from '../state/logging';
import '../i18n/locales/en-surfaces/collab';

interface ShareRecord {
  id: string;
  workflow_id: string;
  user_id: string;
  role: CollabRole;
}

interface UserListProps {
  users: LivePresenceUser[];
  currentUserId?: string;
  currentSessionId?: string;
  currentWorkflowId: string;
  workflowNames?: Record<string, string>;
}

function getInitials(name: string): string {
  return name.split(' ').map(word => word[0]).join('').toUpperCase().slice(0, 2);
}

/**
 * The people in the session, as rows of the collaboration menu: each with
 * their role, and the workflow they are in when it is not the one on screen.
 * The owner of a workflow can change a person's role or remove them there.
 */
export default function UserList({
  users,
  currentUserId,
  currentSessionId,
  currentWorkflowId,
  workflowNames = {},
}: UserListProps) {
  const { t } = useTranslation();
  const [shares, setShares] = useState<Record<string, ShareRecord[]>>({});
  const [menuFor, setMenuFor] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const workflows = useMemo(() => Array.from(new Set(users.map(user => user.workflow_id))), [users]);

  const fetchShares = useCallback(async () => {
    // Roles and removal are kept by the app's own backend; the cloud room has no such records.
    const token = COLLAB_TRANSPORT === 'local' ? collabToken() : null;
    if (!token) return;
    // A host on another machine is asked about the room joined there and no
    // other: a tab of this person's own is not its business.
    const asked = workflows.filter(workflowId => !getCollabHost() || collabHostOf(workflowId));
    const entries = await Promise.all(asked.map(async workflowId => {
      try {
        const data = await apiGet<{ shares?: ShareRecord[] }>(`/api/collab/shares/${workflowId}`, { collabHost: collabHostOf(workflowId) });
        return [workflowId, data.shares ?? []] as const;
      } catch (err) {
        logError('collab.userList.refresh', err);
        return [workflowId, []] as const;
      }
    }));
    setShares(Object.fromEntries(entries));
  }, [workflows]);

  useEffect(() => {
    void fetchShares();
  }, [fetchShares]);

  const currentRoles = useMemo(() => {
    const entries = Object.entries(shares).map(([workflowId, records]) => [
      workflowId,
      records.find(share => share.user_id === currentUserId)?.role,
    ]);
    return Object.fromEntries(entries) as Record<string, CollabRole | undefined>;
  }, [currentUserId, shares]);
  const roleLabel = useCallback((role: CollabRole): string => t(`collab.role.${role}`), [t]);

  const mutateRole = async (user: LivePresenceUser, role: Exclude<CollabRole, 'owner'>) => {
    const token = collabToken();
    if (!token) return;
    setError(null);
    try {
      await apiPost('/api/collab/share', { workflow_id: user.workflow_id, user_id: user.user_id, role }, { collabHost: collabHostOf(user.workflow_id) });
    } catch (err) {
      logError('collab.userList.roleChange', err);
      setError(t('collab.userListRoleChangeError', { name: user.name }));
      return;
    }
    setMenuFor(null);
    void fetchShares();
  };

  const kickUser = async (user: LivePresenceUser) => {
    const token = collabToken();
    const share = shares[user.workflow_id]?.find(record => record.user_id === user.user_id);
    if (!token || !share) return;
    setError(null);
    try {
      await apiDelete(`/api/collab/share/${share.id}`, { collabHost: collabHostOf(user.workflow_id) });
    } catch (err) {
      logError('collab.userList.remove', err);
      setError(t('collab.userListRemoveError', { name: user.name }));
      return;
    }
    setMenuFor(null);
    void fetchShares();
  };

  // Inside the collaboration menu: a group of menu items, one per person, so
  // the arrow keys go through the people as through the other rows. A person
  // whose access this person manages opens the ways to change it; the others
  // are there to be read.
  return (
    <div className="collab-user-list" role="group" aria-label={t('collab.badgeActiveUsers')}>
      {error ? <div className="collab-user-list-error" role="alert">{error}</div> : null}
      {users.length === 0 ? <div className="collab-user-list-empty">{t('collab.userListNoLiveSessions')}</div> : null}
      {users.map(user => {
        const itemKey = `${user.workflow_id}:${user.session_id}`;
        const workflowRole = shares[user.workflow_id]?.find(share => share.user_id === user.user_id)?.role ?? user.role;
        const canAdmin = currentRoles[user.workflow_id] === 'owner'
          && user.user_id !== currentUserId
          && workflowRole !== 'owner';
        const you = user.session_id === currentSessionId || (!currentSessionId && user.user_id === currentUserId);
        const here = user.workflow_id === currentWorkflowId;
        // The person's own colour, as on their cursor; the text on it is chosen to read.
        const colors = { '--collab-user-color': user.color, color: textColorOn(user.color) } as CSSProperties;
        return (
          <div key={itemKey} className={`collab-user${here ? ' is-here' : ''}`}>
            <button
              type="button"
              role="menuitem"
              className="collab-user-row"
              title={canAdmin ? t('collab.userListManageAccess') : undefined}
              aria-haspopup={canAdmin ? 'true' : undefined}
              aria-expanded={canAdmin ? menuFor === itemKey : undefined}
              aria-disabled={canAdmin ? undefined : 'true'}
              onClick={() => { if (canAdmin) setMenuFor(menuFor === itemKey ? null : itemKey); }}
            >
              <span className="collab-user-avatar" style={colors} aria-hidden="true">{getInitials(user.name)}</span>
              <span className="collab-user-text">
                <span className="collab-user-name-line">
                  <span className="collab-user-name">
                    {user.name}{you ? ` ${t('collab.userListYouSuffix')}` : ''}
                  </span>
                  <span className="collab-user-role">{roleLabel(workflowRole)}</span>
                </span>
                {!here ? (
                  <span className="collab-user-where">
                    {t('collab.userListInWorkflow', {
                      name: workflowNames[user.workflow_id] || t('collab.userListWorkflowFallback', { id: user.workflow_id.slice(0, 12) }),
                    })}
                  </span>
                ) : null}
              </span>
              {canAdmin ? <span className="collab-user-manage" aria-hidden="true"><Icon name="more" size={13} /></span> : null}
            </button>
            {menuFor === itemKey ? (
              <div className="collab-user-access" role="group" aria-label={t('collab.userListManageAccess')}>
                {(['editor', 'commenter', 'viewer'] as const).map(role => (
                  <button key={role} type="button" role="menuitem" className="btn btn-xs" onClick={() => void mutateRole(user, role)}>
                    {t('collab.userListMakeRole', { role: roleLabel(role).toLowerCase() })}
                  </button>
                ))}
                <button type="button" role="menuitem" className="btn btn-xs is-danger" onClick={() => void kickUser(user)}>
                  {t('collab.userListKickUser')}
                </button>
              </div>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}
