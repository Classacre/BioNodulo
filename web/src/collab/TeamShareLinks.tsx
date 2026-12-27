import { useCallback, useEffect, useRef, useState } from 'react';
import { useAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import { getCommandContext } from '../commands/context';
import { collabSessionAtom } from '../state/collabSession';
import { confirmDialog } from '../state/dialogs';
import { logError } from '../state/logging';
import { toast } from '../state/notifications';
import { cancelCloudInvite, linkEndDay, openCloudInvites, type CloudInviteListed } from './cloudInvite';
import '../i18n/locales/en-surfaces/collab';

/** Whether this person is here as one of the workflow's team: only then the editor has its row. */
const ofTheTeam = (workflowId: string) => Boolean(getCommandContext()?.services.cloudRows()?.queue.isServerBacked(workflowId));

/**
 * The share links of a cloud workflow that still work, for the team that owns
 * it: who made each one, and a way to cancel it. A link works on when its
 * maker has left the team, so it is marked then. A guest who came by a link is
 * shown nothing, and nothing is asked for them.
 */
export default function TeamShareLinks({ workflowId }: { workflowId: string }) {
  const [shown] = useState(() => ofTheTeam(workflowId));
  return shown ? <LinksOfTheTeam workflowId={workflowId} /> : null;
}

function LinksOfTheTeam({ workflowId }: { workflowId: string }) {
  const { t } = useTranslation();
  const [session, setSession] = useAtom(collabSessionAtom);
  const linkAbove = session.cloudLink?.workflowId === workflowId ? session.cloudLink.id : null;
  const [links, setLinks] = useState<readonly CloudInviteListed[] | null>(null);
  const [failed, setFailed] = useState(false);
  // Kept apart from the list: an answer that was on its way does not bring a cancelled link back.
  const [cancelled, setCancelled] = useState<ReadonlySet<string>>(new Set());
  const [cancelling, setCancelling] = useState<string | null>(null);

  const asked = useRef(0);
  const load = useCallback(async () => {
    const turn = asked.current += 1;
    setFailed(false);
    try {
      const open = await openCloudInvites(workflowId);
      if (turn === asked.current) setLinks(open);
    } catch (err) {
      logError('collab.shareLinks.list', err);
      if (turn === asked.current) setFailed(true);
    }
  }, [workflowId]);
  // Read again when a link was made or taken away in the dialog above.
  useEffect(() => {
    void load();
    return () => { asked.current += 1; };
  }, [load, linkAbove]);

  const cancel = async (link: CloudInviteListed) => {
    const ok = await confirmDialog({
      title: t('collab.links.cancelTitle'),
      message: t('collab.links.cancelMessage'),
      confirmLabel: t('collab.links.cancel'),
      cancelLabel: t('collab.links.keep'),
      tone: 'danger',
    });
    if (!ok) return;
    setCancelling(link.id);
    try {
      await cancelCloudInvite(link.id);
      setCancelled(before => new Set(before).add(link.id));
      setSession(now => (now.cloudLink?.id === link.id ? { ...now, cloudLink: null } : now));
      toast.success(t('collab.links.cancelled'));
    } catch (err) {
      logError('collab.shareLinks.cancel', err);
      toast.error(t('collab.links.cancelFailed'));
      // The answer may have been lost behind a cancel that was made: the list says it.
      void load();
    } finally {
      setCancelling(null);
    }
  };

  const maker = ({ madeBy }: CloudInviteListed) => {
    if (!madeBy) return t('collab.links.makerUnknown');
    return madeBy.name ? t('collab.links.madeBy', { name: madeBy.name }) : t('collab.links.makerNoName');
  };
  const open = links?.filter(link => !cancelled.has(link.id)) ?? null;

  return (
    <section className="share-section" aria-labelledby="share-links-title">
      <div className="share-section-title" id="share-links-title">{t('collab.links.title')}</div>
      {failed && (
        <div className="share-links-problem" role="alert">
          {t('collab.links.loadFailed')}
          <button type="button" className="btn btn-xs" onClick={() => void load()}>{t('common.retry')}</button>
        </div>
      )}
      {!open && !failed && <div className="share-hint" role="status">{t('common.loading')}</div>}
      {open?.length === 0 && <div className="share-hint">{t('collab.links.none')}</div>}
      {open && open.length > 0 && (
        <ul className="share-list share-links">
          {open.map(link => (
            <li key={link.id} className="share-entry">
              <div className="share-link-text">
                <div className="share-link-maker">{maker(link)}</div>
                {link.madeBy && !link.madeBy.inTeam && <div className="share-link-left">{t('collab.links.leftTeam')}</div>}
                <div className="share-link-facts">
                  {link.id === linkAbove && <span>{t('collab.links.shownAbove')}</span>}
                  <span>
                    {link.maxUses === null
                      ? t('collab.links.used', { count: link.useCount })
                      : t('collab.links.usedOf', { count: link.useCount, max: link.maxUses })}
                  </span>
                  <span>{link.expiresAt ? t('collab.links.ends', { date: linkEndDay(link.expiresAt) }) : t('collab.links.noEnd')}</span>
                </div>
              </div>
              <span className="share-role" data-role={link.role}>
                {t(link.role === 'viewer' ? 'collab.shareRoleViewer' : 'collab.shareRoleEditor')}
              </span>
              <button type="button" className="btn btn-xs is-danger" disabled={cancelling !== null} onClick={() => void cancel(link)}>
                {t('collab.links.cancel')}
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
