// The two places a collaboration room can live, behind one interface. The
// session (useCollabSession) picks one from COLLAB_TRANSPORT and never asks
// which it got.

import type { TFunction } from 'i18next';
import { getDefaultStore } from 'jotai';
import { apiPost } from '../../api/client';
import type { CollabHost } from '../../api/remoteBase';
import { toast } from '../../components/ui';
import { activeModalAtom, openModal } from '../../features/modals/modalRegistry';
import i18n from '../../i18n';
import type { CollabSessionState } from '../../state/collabSession';
import { logError } from '../../state/logging';
import { openWorkflowNamesAtom } from '../../state/openTab';
import type { Workflow } from '../../types';
import { createCloudInvite, linkEndDay } from '../cloudInvite';
import { COLLAB_TRANSPORT } from '../config';
import { passwordsInOpenWorkflow } from '../passwordsInLink';
import { noteEnded, noteShared, sharedHere } from '../sharedHere';
import { buildCloudLandingUrl, buildCollabRoomUrl, CLOUD_HOST, type CollabLinkTarget } from '../shareLinks';
import { resolveTunnelBase } from '../tunnelBase';
import '../../i18n/locales/en-surfaces/collab';

/** What the session needs from the editor around it. */
export interface SessionShell {
  /** The workflow on screen. */
  getWorkflow: () => Workflow;
  /**
   * Brings the workflow of a room that was just joined on screen, under the
   * room's id, without touching a tab that holds work: the open tab of that
   * workflow, or the tab on screen when it is blank and untouched, or a tab
   * of its own. An open tab with that id that holds something else than the
   * room keeps it under a new id. `content` is what the tab starts with (the
   * workflow an invitation handed over); without it the tab is filled by the
   * room. `own`: the room is of this person's own workflow, whose open tab is
   * the room's source.
   */
  openRoomTab: (workflowId: string, room?: { content?: Workflow; own?: boolean }) => void;
  /** Opens a team workflow in a tab and shows it; false when it cannot be opened. */
  openCloudWorkflow: (id: string) => Promise<boolean>;
  /** The rooms of this session that this person hosts. */
  hostedRooms: () => string[];
}

/** What an opened room adds to the session. */
export type OpenedRoom = Partial<Pick<CollabSessionState, 'host' | 'invite' | 'joined' | 'publicBaseUrl' | 'cloudLink'>>;

export interface SessionTransport {
  /** Opens a room for the workflow on screen, makes its share link and tells the person. */
  create: (shell: SessionShell, t: TFunction) => Promise<OpenedRoom>;
  /** Joins the room a link names and tells the person. Resolves null when the room cannot be opened. */
  join: (target: CollabLinkTarget, shell: SessionShell, t: TFunction) => Promise<OpenedRoom | null>;
  /**
   * The person leaves the session, or (`endedByHost`) its host ended it.
   * Answers the names of the workflows whose session could not be ended:
   * people are still in them, or still get in.
   */
  leave: (shell: SessionShell, how: { endedByHost: boolean }) => string[] | Promise<string[]>;
}

/** The ids a room can have (the backend's rule). It refuses a request that names another one whole. */
const ROOM_ID = /^[a-zA-Z0-9._:-]{1,160}$/;

function roleLabel(t: TFunction, role: string): string {
  const key = `collab.role.${role}`;
  const translated = t(key);
  return translated === key ? role : translated;
}

/**
 * The role this person has now in a room they joined on the app's own backend,
 * or at the `host` behind a tunnel it is at. A host can change it at any time.
 *
 * Asked without the invitation: with it the backend raises a role below the
 * invitation's, and an older one does so also when the host had lowered it.
 */
export async function askRoomRole(workflowId: string, host: CollabHost | null): Promise<string> {
  const { role } = await apiPost<{ role?: unknown }>('/api/collab/rooms/join', {
    workflow_id: workflowId, invite_token: null,
  }, { collabHost: host });
  if (typeof role !== 'string' || !role) throw new Error('The room did not say which role this person has');
  // On another machine nobody is the owner, whatever its host answers.
  return host && role === 'owner' ? 'editor' : role;
}

/**
 * Rooms without a link of this browser that a stop could not ask the backend
 * about, with their names. Leaving closed them here, so only this names them
 * when the person tries again.
 */
let unasked: ReadonlyMap<string, string> = new Map();

/**
 * A room on the app's own backend. The host creates it and hands out a link
 * through a public tunnel when one can be had; a guest joins with the
 * invitation the link carries.
 */
export const localRoomTransport: SessionTransport = {
  async create(shell, t) {
    const workflow = shell.getWorkflow();
    const room = await apiPost<{
      workflow_id: string;
      invite_token: string;
      role: string;
      public_url?: string | null;
    }>('/api/collab/rooms', { workflow_id: workflow.id, role: 'editor' }, { collabHost: null });
    // From here on the link lets people in, whatever becomes of the steps below.
    noteShared(room.workflow_id, workflow.name);
    const tunnelBase = await resolveTunnelBase(room.public_url);
    // What a guest starts from before the room's document reaches them: a
    // starting point for a room that holds nothing yet. A room people worked
    // in keeps what it holds, and the first sync settles what this tab and
    // that room do with each other. The parameters and comments are named
    // also when there are none (a backend that replaces the room anyway must
    // not keep those of an earlier session).
    await apiPost(`/api/collab/workflows/${encodeURIComponent(room.workflow_id)}/snapshot`, {
      workflow: { ...workflow, parameters: workflow.parameters ?? [], comments: workflow.comments ?? [] },
      only_if_empty: true,
    }, { collabHost: null });
    const url = tunnelBase
      ? buildCloudLandingUrl({ cloudHost: CLOUD_HOST, tunnelBase, workflowId: room.workflow_id, inviteToken: room.invite_token })
      : buildCollabRoomUrl(room.workflow_id, room.invite_token);
    try {
      if (!navigator.clipboard) throw new Error('Clipboard unavailable');
      await navigator.clipboard.writeText(url);
      toast.success(t('collab.linkCopied'), {
        message: tunnelBase ? t('collab.appCreateLinkCopiedPublic') : t('collab.appCreateLinkCopiedLocal'),
      });
    } catch {
      toast.success(t('collab.badgeLinkReady'), {
        message: tunnelBase ? t('collab.appCreateLinkReadyPublic') : t('collab.appCreateLinkReadyLocal'),
      });
    }
    openModal('share');
    return {
      invite: { workflowId: room.workflow_id, inviteToken: room.invite_token },
      publicBaseUrl: tunnelBase,
    };
  },

  async join(target, shell, t) {
    // The backend is asked first: a join it refuses changes nothing on screen.
    const host = target.host ?? null;
    const joined = await apiPost<{ workflow_id: string; role: string }>('/api/collab/rooms/join', {
      workflow_id: target.workflowId,
      invite_token: target.inviteToken || null,
    }, { collabHost: host });
    // The owner of a workflow who follows a link to it is its host, not a
    // guest. On another machine nobody is: what a host answers there must not
    // make a tab of this person's the source of its room.
    const own = !host && joined.role === 'owner';
    shell.openRoomTab(target.workflowId, { own });
    toast.success(t('collab.appJoinedCollaboration'), {
      message: t('collab.appConnectedAsRole', { role: roleLabel(t, joined.role) }),
    });
    return {
      host,
      invite: target.inviteToken ? target : null,
      joined: own ? null : { workflowId: target.workflowId, role: joined.role },
    };
  },

  async leave(shell, { endedByHost }) {
    // The host ends the session of its rooms: everyone else in them is told,
    // and their links stop working. Those are the rooms that are open now and
    // every workflow a link was made for, also when its tab is closed.
    if (endedByHost) return [];
    const shared = sharedHere();
    const hosted = [...new Set([...shell.hostedRooms(), ...shared.keys(), ...unasked.keys()])].filter(id => ROOM_ID.test(id));
    if (hosted.length === 0) return [];
    const openNames = getDefaultStore().get(openWorkflowNamesAtom);
    const names = new Map(hosted.map(id => [id, shared.get(id) || openNames[id] || unasked.get(id) || i18n.t('common.untitled')]));
    let ended: ReadonlySet<string>;
    try {
      const answer = await apiPost<{ ended?: string[] }>('/api/collab/rooms/end', { workflow_ids: hosted }, { collabHost: null });
      ended = new Set(answer.ended);
    } catch (err) {
      logError('collab.room.end', err);
      unasked = new Map([...names].filter(([id]) => !shared.has(id)));
      return [...names.values()];
    }
    unasked = new Map();
    noteEnded(ended);
    // A room the backend left alone that no link was made for here is somebody
    // else's: a guest of several rooms is known as one in the last of them only.
    return hosted.filter(id => shared.has(id) && !ended.has(id)).map(id => names.get(id)!);
  },
};

/**
 * A room in the hosted editor. It is the team's workflow: teammates who open
 * the workflow are in it, and a share link lets anyone else in as a guest.
 */
export const cloudInviteTransport: SessionTransport = {
  async create(shell, t) {
    const workflowId = shell.getWorkflow().id ?? '';
    // A session on the person's own workflow: they are nobody's guest in it.
    let opened: OpenedRoom = { joined: null };
    try {
      const { id, link, expiresAt } = await createCloudInvite(workflowId, 'editor');
      opened = { ...opened, cloudLink: { workflowId, link, id, expiresAt } };
      navigator.clipboard?.writeText(link).catch(() => undefined);
      toast.success(t('collab.badgeLinkReady'), {
        message: expiresAt ? t('collab.cloudShareLinkReadyUntil', { date: linkEndDay(expiresAt) }) : t('collab.cloudShareLinkReady'),
      });
      // The Share dialog says it itself.
      const passwords = getDefaultStore().get(activeModalAtom)?.id === 'share' ? null : passwordsInOpenWorkflow(workflowId);
      if (passwords) toast.warning(t('collab.linkPasswordTitle'), { message: passwords, duration: null });
    } catch (err) {
      // The link is an extra: the room still works for the team without one.
      logError('collab.invite.create', err);
      toast.info(t('collab.badgeLinkReady'), { message: t('collab.cloudCollabOn') });
    }
    // Asked for from the Share dialog, the link is shown there.
    if (getDefaultStore().get(activeModalAtom)?.id !== 'share') openModal('invite');
    return opened;
  },

  async join(target, shell, t) {
    if (!await shell.openCloudWorkflow(target.workflowId)) {
      toast.error(t('collab.appJoinError'));
      return null;
    }
    toast.success(t('collab.appJoinedCollaboration'), { message: t('collab.cloudCollabOn') });
    return {};
  },

  leave: () => [],
};

export const sessionTransport: SessionTransport = COLLAB_TRANSPORT === 'cloud' ? cloudInviteTransport : localRoomTransport;
