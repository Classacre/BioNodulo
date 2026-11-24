// On-node comment pins + popover, rendered the React Flow way. A pin badge for
// each commented node is drawn in a <ViewportPortal> (flow coords, so it pans/
// zooms with the graph and sits at the node's top-right). Clicking a pin (or
// "Add comment" in the node's context menu) opens a popover to read the thread,
// resolve, and reply. The popover is drawn on the screen beside its node, as
// the node's log is (popoverPosition): on the side with room, wholly inside
// the canvas less the panels docked over it, not over its node while there is
// room elsewhere, and at the same size at every zoom. Threading and persistence
// are handled upstream (the workflow's comments sync through the yjs collab
// doc); this component is pure presentation + dispatch.
import { useMemo, useState, useCallback } from 'react';
import { ViewportPortal, useReactFlow } from '@xyflow/react';
import { useTranslation } from 'react-i18next';
import type { Comment } from '../../collab/types';
import { markThreadRead, threadHasUnread } from '../../collab/commentReads';
import { NODE_WIDTH } from '../../utils/nodeLayout';
import { popoverPosition, useNodeScreenBox, type PopoverSize } from './NodeLogsPopover';

/** The comment popover: its width, the tallest it grows, and the smallest worth showing beside a node. */
export const COMMENT_POPOVER: PopoverSize = { width: 260, maxHeight: 340, minWidth: 220, minHeight: 150 };

interface NodeCommentsProps {
  comments: Comment[];
  currentUserId: string;
  currentUserName: string;
  currentUserColor: string;
  /** Controlled open thread (set by clicking a pin or the node's context menu). */
  openNodeId: string | null;
  onOpenChange: (nodeId: string | null) => void;
  onAddComment: (content: string, nodeId: string | null, parentId: string | null) => void;
  onResolveComment: (id: string) => void;
  onDeleteComment: (id: string) => void;
  /** Hide all comment pins on the canvas (persisted to a setting upstream). */
  onHideComments: () => void;
}

interface NodeThread {
  nodeId: string;
  count: number;
  unresolved: boolean;
  /** Holds something this reader has not seen (not the same as unresolved). */
  unread: boolean;
  thread: Comment[];
}

// Not memoized: reads live node positions via rf.getNode(), so pins/popover must
// re-render with the canvas as nodes move.
export default function NodeComments({
  comments, currentUserId, currentUserName, currentUserColor,
  openNodeId, onOpenChange,
  onAddComment, onResolveComment, onDeleteComment, onHideComments,
}: NodeCommentsProps) {
  const { t } = useTranslation();
  const rf = useReactFlow();
  const [draft, setDraft] = useState('');

  // Group node-attached comments by node id (top-level threads only; replies
  // hang off their parent's `replies`).
  const byNode = useMemo(() => {
    const map = new Map<string, NodeThread>();
    for (const c of comments) {
      if (!c.node_id || c.parent_id) continue;
      const entry = map.get(c.node_id) ?? { nodeId: c.node_id, count: 0, unresolved: false, unread: false, thread: [] };
      entry.thread.push(c);
      entry.count += 1 + (c.replies?.length ?? 0);
      entry.unresolved = entry.unresolved || !c.resolved;
      map.set(c.node_id, entry);
    }
    for (const entry of map.values()) {
      entry.unread = threadHasUnread(entry.nodeId, entry.thread, currentUserId);
    }
    return map;
  }, [comments, currentUserId]);

  // Opening a thread is what marks it read. Done here rather than in the click
  // handler so opening from the node toolbar counts too.
  const openThread = useCallback((nodeId: string | null) => {
    if (nodeId) markThreadRead(nodeId);
    onOpenChange(nodeId);
  }, [onOpenChange]);

  const closeThread = useCallback(() => onOpenChange(null), [onOpenChange]);

  const submit = useCallback((nodeId: string) => {
    const text = draft.trim();
    if (!text) return;
    onAddComment(text, nodeId, null);
    setDraft('');
  }, [draft, onAddComment]);

  if (byNode.size === 0 && !openNodeId) return null;

  return (
    <>
    <ViewportPortal>
      {[...byNode.values()].map(entry => {
        const node = rf.getInternalNode(entry.nodeId);
        if (!node) return null;
        // Stable width so the pin sits at the true top-right corner immediately
        // (measured?.width is 0 for a frame, which would flash it to the left).
        const w = node.width ?? node.measured?.width ?? NODE_WIDTH;
        // Anchor at the node's top-right corner (the pin's own transform centres
        // it), in absolute flow coordinates, so a node in a frame has its pin on it.
        const x = node.internals.positionAbsolute.x + w;
        const y = node.internals.positionAbsolute.y;
        return (
          // Two elements: the anchor is positioned by transform, the badge
          // inside it animates. One element cannot do both, because the bounce
          // animates `transform` and would overwrite the placement.
          <div
            key={`pin-${entry.nodeId}`}
            className="collab-comment-anchor"
            style={{ transform: `translate(${x}px, ${y}px)` }}
          >
            <button
              type="button"
              className={`collab-comment-pin nodrag nopan ${entry.unresolved ? 'open' : 'resolved'}${entry.unread ? ' unread' : ''}`}
              title={entry.unread
                ? t('canvas.comments.pinTitleUnread', { count: entry.count })
                : t('canvas.comments.pinTitle', { count: entry.count })}
              aria-label={entry.unread
                ? t('canvas.comments.pinTitleUnread', { count: entry.count })
                : t('canvas.comments.pinTitle', { count: entry.count })}
              onClick={(e) => { e.stopPropagation(); openThread(openNodeId === entry.nodeId ? null : entry.nodeId); setDraft(''); }}
            >
              {entry.count}
            </button>
          </div>
        );
      })}
    </ViewportPortal>
    {openNodeId && (
      <CommentPopover
        nodeId={openNodeId}
        thread={byNode.get(openNodeId)?.thread ?? []}
        currentUserId={currentUserId}
        currentUserName={currentUserName}
        currentUserColor={currentUserColor}
        draft={draft}
        onDraft={setDraft}
        onSubmit={() => submit(openNodeId)}
        onClose={closeThread}
        onHideComments={onHideComments}
        onResolveComment={onResolveComment}
        onDeleteComment={onDeleteComment}
      />
    )}
    </>
  );
}

interface CommentPopoverProps {
  nodeId: string;
  thread: Comment[];
  currentUserId: string;
  currentUserName: string;
  currentUserColor: string;
  draft: string;
  onDraft: (text: string) => void;
  onSubmit: () => void;
  onClose: () => void;
  onHideComments: () => void;
  onResolveComment: (id: string) => void;
  onDeleteComment: (id: string) => void;
}

function CommentPopover({
  nodeId, thread, currentUserId, currentUserName, currentUserColor, draft, onDraft, onSubmit, onClose,
  onHideComments, onResolveComment, onDeleteComment,
}: CommentPopoverProps) {
  const { t } = useTranslation();
  const box = useNodeScreenBox(nodeId, onClose);
  if (!box) return null;
  const placement = popoverPosition(box.anchor, box.area, window.innerHeight, COMMENT_POPOVER);
  const hasUnresolved = thread.some(c => !c.resolved);
  return (
    <div
      className="collab-comment-popover nodrag nopan nowheel"
      style={placement}
      onClick={(e) => e.stopPropagation()}
    >
      <div className="collab-comment-popover-head">
        <span>{t('canvas.comments.title')}</span>
        <span className="collab-comment-head-actions">
          {hasUnresolved && (
            <button type="button" title={t('canvas.comments.closeAll')} aria-label={t('canvas.comments.closeAll')} onClick={() => thread.forEach(c => { if (!c.resolved) onResolveComment(c.id); })}>{t('canvas.comments.closeAll')}</button>
          )}
          <button type="button" title={t('canvas.comments.hide')} aria-label={t('canvas.comments.hide')} onClick={() => { onHideComments(); onClose(); }}>{t('canvas.comments.hide')}</button>
          <button type="button" aria-label={t('common.close')} onClick={onClose}><span aria-hidden>✕</span></button>
        </span>
      </div>
      <div className="collab-comment-thread">
        {thread.length === 0 && <p className="collab-comment-empty">{t('canvas.comments.empty')}</p>}
        {thread.map(c => (
          <div key={c.id} className={`collab-comment ${c.resolved ? 'resolved' : ''}`}>
            <div className="collab-comment-meta">
              <span className="collab-comment-author" style={{ color: c.user_color }}>{c.user_name}</span>
              <span className="collab-comment-actions">
                {!c.resolved && (
                  <button type="button" title={t('canvas.comments.resolve')} aria-label={t('canvas.comments.resolve')} onClick={() => onResolveComment(c.id)}><span aria-hidden>✓</span></button>
                )}
                {c.user_id === currentUserId && (
                  <button type="button" className="danger" title={t('canvas.comments.delete')} aria-label={t('canvas.comments.delete')} onClick={() => onDeleteComment(c.id)}><span aria-hidden>🗑</span></button>
                )}
              </span>
            </div>
            <div className="collab-comment-body">{c.content}</div>
            {c.replies?.map(r => (
              <div key={r.id} className="collab-comment-reply">
                <span className="collab-comment-author" style={{ color: r.user_color }}>{r.user_name}</span>
                <div className="collab-comment-body">{r.content}</div>
              </div>
            ))}
          </div>
        ))}
      </div>
      <div className="collab-comment-compose">
        <input
          className="nodrag nopan"
          value={draft}
          placeholder={t('canvas.comments.placeholder')}
          aria-label={t('canvas.comments.placeholder')}
          style={{ ['--collab-user-color' as string]: currentUserColor }}
          onChange={(e) => onDraft(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); onSubmit(); } }}
        />
        <button type="button" onClick={() => onSubmit()} title={`${currentUserName}`}>{t('canvas.comments.send')}</button>
      </div>
    </div>
  );
}
