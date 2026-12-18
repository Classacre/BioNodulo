import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import Dialog from '../ui/Dialog';
import Icon from '../ui/Icon';
import type { WorkflowSummary } from '@bionodulo/contract';
import { listCloudWorkflows } from '../../api/website';
import { logError } from '../../state/logging';
import '../../i18n/locales/en-surfaces/openWorkflow';

interface OpenWorkflowModalProps {
  /** Open an existing cloud workflow as a tab (focus if already open). */
  onOpen: (id: string) => void;
  /** Create a fresh cloud workflow and open it. */
  onNew: () => void;
  onClose: () => void;
}

type ListState =
  | { status: 'loading' }
  | { status: 'failed' }
  | { status: 'loaded'; items: WorkflowSummary[] };

/**
 * Cloud editor "open workflow" picker. Lists the team's saved workflows so the
 * user can open any as a tab, or create a new one. Workflows live in the app now
 * (tabs + runs), so this replaces the dashboard's workflow list as the way to
 * switch between them.
 */
export default function OpenWorkflowModal({ onOpen, onNew, onClose }: OpenWorkflowModalProps) {
  const { t } = useTranslation();
  const [list, setList] = useState<ListState>({ status: 'loading' });
  // An answer that arrives after the picker closed is dropped.
  const openRef = useRef(true);
  useEffect(() => {
    openRef.current = true;
    return () => { openRef.current = false; };
  }, []);

  const load = useCallback(() => {
    setList({ status: 'loading' });
    listCloudWorkflows()
      .then(items => { if (openRef.current) setList({ status: 'loaded', items }); })
      .catch(err => {
        logError('cloud.workflows.list', err);
        // A failed request is not an empty list: say so, and offer to try again.
        if (openRef.current) setList({ status: 'failed' });
      });
  }, []);

  useEffect(() => { load(); }, [load]);

  return (
    <Dialog
      title={t('openWorkflow.title')}
      width={460}
      onClose={onClose}
      footer={
        <>
          <button className="btn" onClick={onClose}>{t('common.close')}</button>
          <button
            className="btn btn-primary"
            onClick={() => { onNew(); onClose(); }}
          >
            <Icon name="plus" size={14} /> {t('openWorkflow.new')}
          </button>
        </>
      }
    >
      <div style={{ maxHeight: 360, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 4 }}>
        {list.status === 'loading' && (
          <div style={{ padding: 16, color: 'var(--muted)' }}>{t('common.loading')}</div>
        )}
        {list.status === 'failed' && (
          <div role="alert" style={{ padding: 16, display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
            <span style={{ flex: '1 1 200px' }}>{t('openWorkflow.loadFailed')}</span>
            <button className="btn btn-sm" onClick={load}>{t('common.retry')}</button>
          </div>
        )}
        {list.status === 'loaded' && list.items.length === 0 && (
          <div style={{ padding: 16, color: 'var(--muted)' }}>
            {t('openWorkflow.empty')}
          </div>
        )}
        {list.status === 'loaded' && list.items.map(wf => (
          <button
            key={wf.id}
            className="btn"
            style={{ justifyContent: 'flex-start', textAlign: 'left' }}
            onClick={() => { onOpen(wf.id); onClose(); }}
          >
            <Icon name="template" size={14} />
            <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {wf.name || t('common.untitled')}
            </span>
          </button>
        ))}
      </div>
    </Dialog>
  );
}
