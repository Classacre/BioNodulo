import { useLayoutEffect, useRef, useState } from 'react';
import type { CSSProperties, KeyboardEvent, ReactNode } from 'react';
import { atom, useAtom, useAtomValue, useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import type { Comment, CollabUser } from './types';
import Icon from '../components/ui/Icon';
import { confirmDialog } from '../components/ui';
import { selectedNodeIdAtom } from '../state/uiAtoms';
import { cloudConfigAtom } from '../state/appAtoms';
import { cloudInviteSessionAtom } from '../auth/inviteSession';
import { resolveBrowserStorageScope } from '../utils/browserStorageScope';
import { getMcpRuntime } from '../mcp/runtime';
import { textColorOn } from '../utils/typeColors';
import '../i18n/locales/en-surfaces/collab';

interface CommentsPanelProps {
  workflowId?: string;
  /** Flat comment list for the active workflow (threads via parent_id). */
  comments: Comment[];
  currentUser: CollabUser;
  isOpen: boolean;
  onClose: () => void;
  onFocusNode?: (nodeId: string) => void;
  /** The name of a node of the open workflow, or null when the workflow has no such node. */
  nodeName?: (nodeId: string) => string | null;
  onAddComment: (content: string, nodeId: string | null, parentId: string | null) => void;
  onResolveComment: (id: string) => void;
  onDeleteComment: (id: string) => void;
}

/** A comment and a reply being typed. */
interface CommentDraft {
  text: string;
  /**
   * The node the comment was started for (null: the workflow), fixed when the
   * first character is typed: what is selected can change before it is sent.
   */
  nodeId: string | null;
  /** The comment the reply form is open under. */
  replyTo: string | null;
  reply: string;
}

const EMPTY_DRAFT: CommentDraft = { text: '', nodeId: null, replyTo: null, reply: '' };

/**
 * What is being typed in the comments, per person and workflow, in memory
 * only. The panel is unmounted when another occupant takes the right side or
 * Escape closes it; the draft waits here for it to come back.
 */
const commentDraftsAtom = atom<Record<string, CommentDraft>>({});

const guestSessionIds = new WeakMap<object, number>();
let nextGuestSessionId = 0;
/** One number per guest invitation session, so a draft never shows in another one. */
function guestSessionId(session: object): number {
  let id = guestSessionIds.get(session);
  if (id === undefined) { id = ++nextGuestSessionId; guestSessionIds.set(session, id); }
  return id;
}

/** Escape in a field that holds text is the field's: the panel stays open with it. */
function keepTextOnEscape(event: KeyboardEvent<HTMLTextAreaElement>): boolean {
  if (event.key !== 'Escape') return false;
  if (!event.nativeEvent.isComposing && event.currentTarget.value.trim() === '') return false;
  event.preventDefault();
  event.stopPropagation();
  return true;
}

function getInitials(name: string): string {
  return name.split(' ').map(w => w[0]).join('').toUpperCase().slice(0, 2);
}

function timeAgo(ts: string, translate: (key: string, options?: Record<string, unknown>) => string): string {
  const s = Math.floor((Date.now() - new Date(ts).getTime()) / 1000);
  if (s < 60) return translate('collab.timeJustNow');
  if (s < 3600) return translate('collab.timeMinutesAgo', { count: Math.floor(s / 60) });
  if (s < 86400) return translate('collab.timeHoursAgo', { count: Math.floor(s / 3600) });
  return translate('collab.timeDaysAgo', { count: Math.floor(s / 86400) });
}

function renderCommentContent(text: string, resolved: boolean): ReactNode {
  const parts: ReactNode[] = [];
  const mentionRe = /@(\w+)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = mentionRe.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parts.push(text.slice(lastIndex, match.index));
    }
    parts.push(
      <span key={`${match.index}-${match[0]}`} className="comment-mention">
        {match[0]}
      </span>,
    );
    lastIndex = match.index + match[0].length;
  }

  if (lastIndex < text.length) {
    parts.push(text.slice(lastIndex));
  }

  return resolved ? <s>{parts}</s> : parts;
}

/** Nest a flat comment list into root comments + their replies (by parent_id). */
function buildThreads(comments: Comment[]): Comment[] {
  const byParent = new Map<string, Comment[]>();
  for (const c of comments) {
    if (!c.parent_id) continue;
    const list = byParent.get(c.parent_id) ?? [];
    list.push(c);
    byParent.set(c.parent_id, list);
  }
  const byTime = (a: Comment, b: Comment) => a.created_at.localeCompare(b.created_at);
  return comments
    .filter(c => !c.parent_id)
    .sort(byTime)
    .map(root => ({ ...root, replies: (byParent.get(root.id) ?? []).sort(byTime) }));
}

export default function CommentsPanel(props: CommentsPanelProps) {
  const config = useAtomValue(cloudConfigAtom);
  const invite = useAtomValue(cloudInviteSessionAtom);
  const runtime = getMcpRuntime();
  const scope = resolveBrowserStorageScope(config, Boolean(invite && !invite.member));
  const guestSession = invite && !invite.member ? invite : null;
  const inviteEpoch = useRef({ session: guestSession, value: 0 });
  if (inviteEpoch.current.session !== guestSession) {
    inviteEpoch.current = { session: guestSession, value: inviteEpoch.current.value + 1 };
  }
  const workflowId = props.workflowId ?? props.comments[0]?.workflow_id ?? null;
  const owner = JSON.stringify([scope.identity, runtime?.teamId, props.currentUser.id, workflowId, inviteEpoch.current.value]);
  const draftKey = JSON.stringify([scope.identity, runtime?.teamId, props.currentUser.id, workflowId,
    guestSession ? guestSessionId(guestSession) : null]);
  const selectedNodeId = useAtomValue(selectedNodeIdAtom);
  const setSelectedNodeId = useSetAtom(selectedNodeIdAtom);
  const previousOwner = useRef(owner);
  const ownerChanged = previousOwner.current !== owner;
  useLayoutEffect(() => {
    if (previousOwner.current !== owner) setSelectedNodeId(null);
    previousOwner.current = owner;
  }, [owner, setSelectedNodeId]);
  return <ScopedCommentsPanel key={owner} {...props} draftKey={draftKey} selectedNodeId={ownerChanged ? null : selectedNodeId} />;
}

function ScopedCommentsPanel({ comments, currentUser, isOpen, onClose, onFocusNode, nodeName, onAddComment, onResolveComment, onDeleteComment, selectedNodeId, draftKey }: CommentsPanelProps & { selectedNodeId: string | null; draftKey: string }) {
  const { t } = useTranslation();
  const [drafts, setDrafts] = useAtom(commentDraftsAtom);
  const { text: newContent, nodeId: draftNodeId, replyTo, reply: replyContent } = drafts[draftKey] ?? EMPTY_DRAFT;
  const updateDraft = (change: Partial<CommentDraft>) => setDrafts(all => {
    const previous = all[draftKey] ?? EMPTY_DRAFT;
    const next = { ...previous, ...change };
    if (next.text === '') next.nodeId = null;
    else if (previous.text === '') next.nodeId = selectedNodeId;
    const { [draftKey]: _previous, ...others } = all;
    return next.text === '' && next.replyTo === null && next.reply === '' ? others : { ...others, [draftKey]: next };
  });
  const setNewContent = (text: string) => updateDraft({ text });
  const setReplyTo = (id: string | null) => updateDraft({ replyTo: id });
  const setReplyContent = (reply: string) => updateDraft({ reply });
  const [showAll, setShowAll] = useState(true);
  const alive = useRef(true);
  useLayoutEffect(() => {
    alive.current = true;
    return () => { alive.current = false; };
  }, []);

  if (!isOpen) return null;

  const scoped = selectedNodeId && !showAll
    ? comments.filter(c => c.node_id === selectedNodeId || comments.some(p => p.id === c.parent_id && p.node_id === selectedNodeId))
    : comments;
  const threads = buildThreads(scoped);
  const unresolvedCount = comments.filter(c => !c.resolved).length;

  // A node that was deleted while the comment was being written leaves it on the workflow.
  const draftNodeName = draftNodeId ? nodeName?.(draftNodeId) ?? null : null;
  const draftTarget = newContent === '' ? null
    : draftNodeId && (draftNodeName !== null || !nodeName) ? draftNodeId : null;

  const handleSubmit = () => {
    if (!newContent.trim()) return;
    onAddComment(newContent.trim(), draftTarget, null);
    setNewContent('');
  };

  const handleCommentKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (keepTextOnEscape(event) || event.key !== 'Enter' || event.shiftKey) return;
    event.preventDefault();
    handleSubmit();
  };

  const handleReply = (parentId: string) => {
    if (!replyContent.trim()) return;
    // A reply belongs to its thread, whatever is selected when it is sent.
    onAddComment(replyContent.trim(), comments.find(comment => comment.id === parentId)?.node_id ?? null, parentId);
    updateDraft({ replyTo: null, reply: '' });
  };

  const handleReplyKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>, parentId: string) => {
    if (keepTextOnEscape(event) || event.key !== 'Enter' || event.shiftKey) return;
    event.preventDefault();
    handleReply(parentId);
  };

  const handleDelete = async (commentId: string) => {
    const ok = await confirmDialog({
      title: t('collab.commentsDeleteTitle'),
      message: t('collab.commentsDeleteMessage'),
      confirmLabel: t('common.delete'),
      tone: 'danger',
    });
    if (!ok || !alive.current) return;
    onDeleteComment(commentId);
  };

  const avatar = (color: string): CSSProperties => ({ '--collab-user-color': color, color: textColorOn(color) } as CSSProperties);

  return (
    <div className="comments-drawer">
      <div className="comments-head">
        <div className="comments-title">
          <strong>{t('collab.commentsTitle')}</strong>
          <span className="comments-count">({unresolvedCount})</span>
        </div>
        <div className="comments-head-actions">
          {selectedNodeId && (
            <button type="button" className="btn btn-xs" onClick={() => setShowAll(v => !v)}>
              {showAll ? t('collab.commentsNodeOnly') : t('collab.commentsShowAll')}
            </button>
          )}
          <button type="button" className="btn btn-icon btn-sm" onClick={onClose} title={t('common.close')}><Icon name="close" size={14} /></button>
        </div>
      </div>

      <div className="comments-list">
        {threads.length === 0 && (
          <div className="collab-sheet-empty">
            {selectedNodeId && !showAll ? t('collab.commentsEmptyNode', { showAll: t('collab.commentsShowAll') }) : t('collab.commentsEmptyAll')}
          </div>
        )}
        {threads.map(comment => (
          <div key={comment.id} className={`comment-thread${comment.resolved ? ' is-resolved' : ''}`}>
            <div className="comment-head">
              <div className="comment-avatar" style={avatar(comment.user_color)} aria-hidden="true">{getInitials(comment.user_name)}</div>
              <div className="comment-who">
                <span className="comment-author">{comment.user_name}</span>
                <span className="comment-time">{timeAgo(comment.created_at, t)}</span>
              </div>
              {!comment.resolved && (
                <button type="button" className="btn btn-icon btn-xs" onClick={() => onResolveComment(comment.id)} title={t('collab.resolveComment')}><Icon name="check" size={12} /></button>
              )}
              {comment.user_id === currentUser.id && (
                <button type="button" className="btn btn-icon btn-xs" onClick={() => handleDelete(comment.id)} title={t('common.delete')}><Icon name="trash" size={12} /></button>
              )}
            </div>
            <div className="comment-body">
              {renderCommentContent(comment.content, comment.resolved)}
            </div>
            <div className="comment-actions">
              <button type="button" className="btn btn-xs" onClick={() => setReplyTo(replyTo === comment.id ? null : comment.id)}>{t('collab.reply')}</button>
              {comment.node_id && (
                <button
                  type="button"
                  className="btn btn-xs"
                  onClick={() => onFocusNode?.(comment.node_id!)}
                  title={t('collab.commentsFocusNodeTitle')}
                >
                  <Icon name="target" size={10} /> {t('collab.commentsGoToNode')}
                </button>
              )}
            </div>
            {replyTo === comment.id && (
              <div className="comment-reply-form">
                <textarea
                  className="text-input comment-input"
                  value={replyContent}
                  onChange={e => setReplyContent(e.target.value)}
                  onKeyDown={e => handleReplyKeyDown(e, comment.id)}
                  placeholder={t('collab.commentsWriteReplyPlaceholder')}
                  aria-label={t('collab.commentsWriteReplyPlaceholder')}
                />
                <div className="comment-reply-buttons">
                  <button type="button" className="btn btn-sm btn-primary" onClick={() => handleReply(comment.id)}>{t('collab.commentsSend')}</button>
                  <button type="button" className="btn btn-xs" onClick={() => updateDraft({ replyTo: null, reply: '' })}>{t('common.cancel')}</button>
                </div>
              </div>
            )}
            {comment.replies?.length > 0 && comment.replies.map(reply => (
              <div key={reply.id} className={`comment-reply${reply.resolved ? ' is-resolved' : ''}`}>
                <div className="comment-head">
                  <div className="comment-avatar is-small" style={avatar(reply.user_color)} aria-hidden="true">{getInitials(reply.user_name)}</div>
                  <span className="comment-author">{reply.user_name}</span>
                  <span className="comment-time">{timeAgo(reply.created_at, t)}</span>
                  {reply.user_id === currentUser.id && (
                    <button type="button" className="btn btn-icon btn-xs comment-reply-delete" onClick={() => handleDelete(reply.id)} title={t('common.delete')}><Icon name="trash" size={11} /></button>
                  )}
                </div>
                <div className="comment-body">
                  {renderCommentContent(reply.content, reply.resolved)}
                </div>
              </div>
            ))}
          </div>
        ))}
      </div>

      <div className="comments-compose">
        {newContent !== '' && (
          <div className="comments-draft-target">
            {draftTarget
              ? t('collab.commentsDraftOnNode', { name: draftNodeName ?? draftTarget })
              : t('collab.commentsDraftOnWorkflow')}
          </div>
        )}
        <textarea
          className="text-input comment-input"
          value={newContent}
          onChange={e => setNewContent(e.target.value)}
          onKeyDown={handleCommentKeyDown}
          placeholder={selectedNodeId ? t('collab.commentsNodePlaceholder') : t('collab.commentsNewPlaceholder')}
          aria-label={selectedNodeId ? t('collab.commentsNodePlaceholder') : t('collab.commentsNewPlaceholder')}
        />
        <button type="button" className="btn btn-sm btn-primary comments-post" onClick={handleSubmit} disabled={!newContent.trim()}>
          {t('collab.postComment')}
        </button>
      </div>
    </div>
  );
}
