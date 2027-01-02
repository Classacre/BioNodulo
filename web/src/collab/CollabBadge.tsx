import { lazy, useMemo, useRef, useState } from 'react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import { useEditorIdentity } from '../auth/identity';
import { LazySurface } from '../components/layout/ErrorBoundary';
import Icon from '../components/ui/Icon';
import { Menu, type MenuItem } from '../components/ui/Menu';
import { openPanel, toggleComments } from '../features/layout/layoutActions';
import { openModal } from '../features/modals/modalRegistry';
import { authUserAtom, cloudAccountAtom, cloudAccountReadyAtom, cloudConfigAtom, showAuthDialogAtom } from '../state/appAtoms';
import {
  collabConnectionAtom, collabPresenceAtom, collabRoom, collabSessionAtom, collabUnansweredAtom, requestCollab,
  useCollabShare,
} from '../state/collabSession';
import { useRoster } from './awarenessStore';
import { COLLAB_TRANSPORT } from './config';
import type { LivePresenceUser } from './types';

// The people list loads the first time it is opened.
const UserList = lazy(() => import('./UserList'));

interface CollabBadgeProps {
  /** The workflow on screen. */
  currentWorkflowId: string;
  /** Names of the open workflows, for people who are in another one. */
  workflowNames?: Record<string, string>;
}

/** The colour of a state, from the palette (collab.css). */
type BadgeTone = 'neutral' | 'accent' | 'progress' | 'warning' | 'live' | 'error';

interface BadgeStatus {
  tone: BadgeTone;
  /** On the button. */
  text: string;
  /** In the tooltip and at the top of the menu. */
  label: string;
  pulse?: boolean;
}

/**
 * The collaboration button of the top bar and its menu. It says whether
 * others are editing with you (never where runs execute) and, while a session
 * is on, how it is doing: signing in, joining, waiting for an answer, ended
 * by an error, offline, reconnecting, syncing or live; and, after it, that its
 * host ended it. The dot carries the colour; the words stay in the text
 * colour so they read in every palette.
 */
export default function CollabBadge({ currentWorkflowId, workflowNames = {} }: CollabBadgeProps) {
  const { t } = useTranslation();
  const { enabled, hasJoinLink, joinTarget, shareLink } = useCollabShare(currentWorkflowId);
  const { connected, connecting, synced, offline, error, reconnectAttempt, sessionId } = useAtomValue(collabConnectionAtom);
  const session = useAtomValue(collabSessionAtom);
  const waitsForAnswer = useAtomValue(collabUnansweredAtom).includes(currentWorkflowId);
  const authUser = useAtomValue(authUserAtom);
  const signingIn = useAtomValue(showAuthDialogAtom);
  const config = useAtomValue(cloudConfigAtom);
  const editorMode = Boolean(config?.editorMode);
  const credits = useAtomValue(cloudAccountAtom)?.credits.remaining ?? null;
  // To the team, by e-mail: the website refuses it to a person who only gave a name.
  const canInvite = useAtomValue(cloudAccountReadyAtom) && Boolean(authUser);
  const identity = useEditorIdentity(currentWorkflowId);
  const roster = useRoster();
  const presence = useAtomValue(collabPresenceAtom);
  const [open, setOpen] = useState(false);
  const [usersOpen, setUsersOpen] = useState(false);
  const buttonRef = useRef<HTMLButtonElement>(null);
  // The people list belongs to one opening of the menu and to one session: the
  // menu opens plain the next time, so "Active users" always opens the list.
  const closeMenu = () => {
    setOpen(false);
    setUsersOpen(false);
  };
  if (!enabled && usersOpen) setUsersOpen(false);

  // The people present in this room, live, and what the backend's list adds
  // where there is one: each person's role and people in other rooms. That
  // list is read every half minute, so someone who has just joined is known
  // from the room first.
  const users = useMemo<LivePresenceUser[]>(() => {
    if (!enabled) return [];
    const listed = new Set(presence.map(person => person.session_id));
    const here: LivePresenceUser[] = [
      { session_id: sessionId, user_id: identity.id, name: identity.name, color: identity.color, role: 'editor', workflow_id: currentWorkflowId },
      ...roster.map(person => ({
        session_id: person.sessionId, user_id: person.userId, name: person.name, color: person.color,
        role: person.role ?? 'editor', workflow_id: person.workflowId,
      })),
    ];
    return [...presence, ...here.filter(person => !listed.has(person.session_id))];
  }, [presence, enabled, sessionId, identity, currentWorkflowId, roster]);
  const userCount = Math.max(users.length, 1);

  const status = useMemo<BadgeStatus>(() => {
    if (!enabled) {
      if (session.endedByHost) return { tone: 'neutral', text: t('collab.badgeSessionEnded'), label: t('collab.badgeSessionEndedLabel') };
      if (editorMode) return { tone: 'accent', text: t('collab.badgeCloud'), label: t('collab.badgeCloudConnected') };
      if (hasJoinLink) return { tone: 'accent', text: t('collab.badgeJoin'), label: t('collab.badgeLinkReady') };
      return { tone: 'neutral', text: t('collab.badgeOffline'), label: t('collab.badgeDisabled') };
    }
    // Before a room can open: the person is asked who they are.
    if (session.status === 'authPending' || signingIn) {
      return { tone: 'progress', text: t('collab.badgeSigningIn'), label: t('collab.badgeSigningInLabel') };
    }
    if (session.status === 'joining') return { tone: 'progress', text: t('collab.badgeJoining'), label: t('collab.badgeJoiningLabel'), pulse: true };
    if (waitsForAnswer) return { tone: 'warning', text: t('collab.badgeAnswerNeeded'), label: t('collab.badgeAnswerNeededLabel') };
    const retrying = connecting || reconnectAttempt > 0;
    // An error that nothing is retrying has ended the room: refused, or signed out.
    if (error && !connected && !retrying) return { tone: 'error', text: t('collab.badgeOffline'), label: error };
    // In the hosted editor nothing of a session is stored on this computer:
    // what is written while the line is down waits in the page. The desktop
    // keeps its own words, which are true there.
    if (offline && !connected) {
      return {
        tone: 'neutral',
        text: t('collab.badgeOffline'),
        label: t(editorMode ? 'collab.badgeOfflineHosted' : 'collab.badgeLocalChangesSaved'),
      };
    }
    if (retrying && !connected) {
      return {
        tone: 'warning',
        text: reconnectAttempt > 0
          ? t('collab.badgeReconnectingWithAttempt', { count: reconnectAttempt })
          : t('collab.badgeReconnecting'),
        label: t('collab.badgeReconnectingAttempt', { count: reconnectAttempt }),
        pulse: true,
      };
    }
    if (connected && synced) return { tone: 'live', text: t('collab.badgeLiveCount', { count: userCount }), label: t('collab.badgeConnected') };
    if (connected) return { tone: 'progress', text: t('collab.badgeSyncing'), label: t('collab.badgeSynchronizing') };
    return { tone: 'error', text: t('collab.badgeOffline'), label: t('collab.badgeDisconnected') };
  }, [
    editorMode, enabled, hasJoinLink, offline, connected, connecting, synced, reconnectAttempt, error, userCount, t,
    session.status, session.endedByHost, signingIn, waitsForAnswer,
  ]);

  const localRoom = COLLAB_TRANSPORT === 'local';
  const items: MenuItem[] = [
    {
      key: 'status', kind: 'custom', render: () => (
        <div className="collab-menu-status" data-tone={status.tone}>
          <div className="collab-menu-status-line">
            <span className="collab-menu-dot" />
            {status.label}
          </div>
          {error && enabled && error !== status.label && <div className="collab-menu-note">{error}</div>}
        </div>
      ),
    },
    { key: 'status-sep', kind: 'separator' },
    ...(waitsForAnswer && enabled ? [{
      key: 'answer', icon: 'info', label: t('collab.badgeAnswerQuestion'), onClick: () => collabRoom.current?.askAgain(),
    }] : []),
    ...(canInvite ? [{ key: 'invite', icon: 'users', label: t('collab.inviteTitle'), onClick: () => openModal('invite') }] : []),
    ...(enabled ? [
      { key: 'share', icon: 'link', label: t('collab.shareDialogTitle'), onClick: () => openModal('share') },
      {
        key: 'users', icon: 'users', label: t('collab.badgeActiveUsers'), hint: String(userCount), keepOpen: true,
        onClick: () => setUsersOpen(value => !value),
      },
    ] : [
      { key: 'notice', kind: 'custom' as const, render: () => <div className="collab-menu-note">{t('collab.badgeOfflineNotice')}</div> },
      // The links of a cloud workflow work, and are cancelled, whether or not this person is in a session.
      ...(localRoom ? [] : [{ key: 'share', icon: 'link', label: t('collab.shareDialogTitle'), onClick: () => openModal('share') }]),
      { key: 'create', icon: 'link', label: t('collab.badgeCreateLink'), onClick: () => requestCollab({ type: 'create' }) },
      { key: 'join', icon: 'users', label: t('collab.badgeJoinCollaboration'), onClick: () => requestCollab({ type: 'join', target: joinTarget }) },
    ]),
    ...(usersOpen && enabled ? [{
      key: 'user-list', kind: 'custom' as const, render: () => (
        <LazySurface name={t('collab.badgeActiveUsers')} onClose={() => setUsersOpen(false)}>
          <UserList
            users={users}
            currentUserId={identity.id}
            currentSessionId={sessionId}
            currentWorkflowId={currentWorkflowId}
            workflowNames={workflowNames}
          />
        </LazySurface>
      ),
    }] : []),
    // Comments are kept with the workflow, in a session or not.
    { key: 'comments', icon: 'comment', label: t('collab.commentsTitle'), onClick: toggleComments },
    // So are versions, to which an MCP host has no way (the command's own rule), and the audit log.
    { key: 'versions', icon: 'clock', commandId: 'workflow.versions' },
    { key: 'audit', icon: 'activity', commandId: 'workflow.audit' },
    ...(enabled ? [{ key: 'stop', icon: 'circle', label: t('collab.badgeStopCollaboration'), onClick: () => requestCollab({ type: 'leave' }) }] : []),
    { key: 'settings', icon: 'settings', label: t('collab.badgeSettings'), onClick: () => openPanel('settings') },
    ...(enabled && shareLink ? [
      { key: 'link-sep', kind: 'separator' as const },
      { key: 'link', kind: 'custom' as const, render: () => <div className="collab-menu-link">{shareLink}</div> },
    ] : []),
  ];

  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        className="collab-badge btn btn-sm"
        data-tone={status.tone}
        onClick={() => (open ? closeMenu() : setOpen(true))}
        title={t('collab.badgeTitle', { status: status.label })}
        aria-haspopup="menu"
        aria-expanded={open}
      >
        <span className={`collab-badge-dot ${status.pulse ? 'is-pulsing' : ''}`} />
        <Icon name="users" size={13} />
        <span className="collab-badge-label">{status.text}</span>
        {typeof credits === 'number' && (
          <span className="collab-badge-credits" title={t('collab.badgeCreditsTitle', { count: credits })}>
            {t('collab.badgeCredits', { count: credits })}
          </span>
        )}
        <Icon name="chevronDown" size={12} />
      </button>
      {open && (
        <Menu
          items={items}
          anchorRef={buttonRef}
          align="end"
          label={t('collab.badgeTitle', { status: status.label })}
          className="collab-menu"
          onClose={closeMenu}
        />
      )}
    </>
  );
}
