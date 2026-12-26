import { useMemo, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import Dialog from '../../components/ui/Dialog';
import type { ObjectInfo, Workflow } from '../../types';
import type { OpenWorkflow } from '../workflow/openWorkflow';
import { isSame, whatDiffers, withVersion } from './versionContent';
import '../../i18n/locales/en-surfaces/versions';

interface VersionDiffProps {
  /** The version's name, and when the workflow was like it. */
  name: string;
  time: string;
  /** The workflow document the version holds. */
  held: Record<string, unknown>;
  /** The open workflow as last drawn. */
  workflow: Workflow;
  objectInfo: ObjectInfo;
  /** Left out for who may not change the workflow. */
  onRestore?: () => void;
  onClose: () => void;
}

type Change = 'added' | 'removed' | 'modified';

/** One side of a row: what the version, or the workflow as it is now, holds of the entry. */
function Side({ change, label, children }: { change?: Change; label?: string; children?: ReactNode }) {
  if (!change) return <div className="version-diff-cell" />;
  return (
    <div className="version-diff-cell" data-change={change}>
      <div className="version-diff-label">{label}</div>
      {children}
    </div>
  );
}

/**
 * What has changed since a version: the version on the left, the workflow as
 * it is now on the right. A node that differs says which of its settings do,
 * by name: their values can hold a password.
 */
export function VersionDiff({ name, time, held, workflow, objectInfo, onRestore, onClose }: VersionDiffProps) {
  const { t } = useTranslation();
  const difference = useMemo(() => {
    const now = workflow as OpenWorkflow;
    return whatDiffers(withVersion(now, held).workflow, now, objectInfo, {
      title: t('versions.diff.title'), type: t('versions.diff.type'), muted: t('versions.diff.muted'),
      inside: t('versions.diff.inside'), look: t('versions.diff.look'),
    });
  }, [held, workflow, objectInfo, t]);
  const { added, removed, changed, addedLinks, removedLinks, parameters, moved } = difference;
  const counts: Array<[Change, number, string]> = [
    ['added', added.length + addedLinks.length, 'versions.diff.addedCount'],
    ['removed', removed.length + removedLinks.length, 'versions.diff.removedCount'],
    ['modified', changed.length + parameters.length, 'versions.diff.changedCount'],
  ];

  return (
    <Dialog
      title={t('versions.diff.heading')}
      onClose={onClose}
      width={700}
      className="collab-sheet version-diff"
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose}>{t('common.close')}</button>
          {onRestore && !isSame(difference) && (
            <button type="button" className="btn btn-primary" onClick={onRestore}>{t('versions.restoreThis')}</button>
          )}
        </>
      )}
    >
      <div className="version-diff-columns">
        <div>{name}<span>{time}</span></div>
        <div>{t('versions.diff.now')}</div>
      </div>

      <div className="version-diff-list">
        {isSame(difference) && <div className="collab-sheet-empty">{t('versions.diff.same')}</div>}
        {added.map(node => (
          <div key={`added-${node.id}`} className="version-diff-row">
            <Side />
            <Side change="added" label={t('versions.diff.addedNode')}><span>{node.title}</span></Side>
          </div>
        ))}
        {removed.map(node => (
          <div key={`removed-${node.id}`} className="version-diff-row">
            <Side change="removed" label={t('versions.diff.removedNode')}><span>{node.title}</span></Side>
            <Side />
          </div>
        ))}
        {changed.map(node => (
          <div key={`changed-${node.id}`} className="version-diff-row">
            <Side change="modified" label={t('versions.diff.changedNode')}><span>{node.title}</span></Side>
            <Side change="modified" label={t('versions.diff.setDifferently')}>
              {node.titleNow && <span>{node.titleNow}</span>}
              <span>{node.settings.join(', ')}</span>
            </Side>
          </div>
        ))}
        {parameters.length > 0 && (
          <div className="version-diff-row">
            <Side change="modified" label={t('versions.diff.parameters')}><span>{parameters.join(', ')}</span></Side>
            <Side />
          </div>
        )}
        {addedLinks.map((link, index) => (
          <div key={`added-link-${index}`} className="version-diff-row">
            <Side />
            <Side change="added" label={t('versions.diff.addedLink')}><span>{link}</span></Side>
          </div>
        ))}
        {removedLinks.map((link, index) => (
          <div key={`removed-link-${index}`} className="version-diff-row">
            <Side change="removed" label={t('versions.diff.removedLink')}><span>{link}</span></Side>
            <Side />
          </div>
        ))}
        {moved > 0 && <p className="version-diff-moved">{t('versions.diff.moved', { count: moved })}</p>}
      </div>

      <div className="version-diff-summary">
        {counts.map(([change, count, key]) => <span key={change} data-change={change}>{t(key, { count })}</span>)}
      </div>
    </Dialog>
  );
}
