import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { logError } from '../../state/logging';
import { openModal } from '../modals/modalRegistry';
import { whereKept } from '../workflow/whereKept';
import { auditOf } from './auditStores';
import { appName } from './auditText';
import '../../i18n/locales/en-surfaces/auditLog';

/**
 * In the assistant's window: that ChatGPT, Claude or another AI app worked on
 * the open workflow, and the way to what it did. The conversation itself never
 * reaches BioNodulo: an AI app passes on only what it asks BioNodulo to do.
 */
export function ChatWorkNote({ workflowId }: { workflowId: string }) {
  const { t, i18n } = useTranslation();
  const [last, setLast] = useState<{ id: string; app: string; at: string } | null>(null);
  useEffect(() => {
    if (whereKept(workflowId) !== 'cloud') return;
    const { read } = auditOf(workflowId);
    let current = true;
    void read?.({ assistant: true }).then(({ entries }) => {
      const entry = entries.find(candidate => candidate.app !== null);
      if (current && entry?.app) setLast({ id: workflowId, app: entry.app, at: entry.at });
    }).catch((error: unknown) => logError('auditLog.chatWork', error));
    return () => { current = false; };
  }, [workflowId]);

  if (last?.id !== workflowId) return null;
  const when = new Intl.DateTimeFormat(i18n.language, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(last.at));
  return (
    <div className="ai-chat-work">
      <p>{t('auditLog.chatWorked', { app: appName(last.app, t), when })}</p>
      <button type="button" className="btn btn-xs" onClick={() => openModal('audit', { assistantOnly: true })}>{t('auditLog.chatWorkedShow')}</button>
    </div>
  );
}
