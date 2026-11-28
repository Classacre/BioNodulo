import React from 'react';
import { useTranslation } from 'react-i18next';
import type { VersionDiffResult } from './types';
import Dialog from '../components/ui/Dialog';
import '../i18n/locales/en-surfaces/collab';

interface VersionDiffProps {
  versionA: { id: string; name: string };
  versionB: { id: string; name: string };
  diff: VersionDiffResult;
  isOpen: boolean;
  onClose: () => void;
}

type Change = 'added' | 'removed' | 'modified';

/** One side of a row: what a version holds of the entry, or nothing. */
function Side({ change, label, children }: { change: Change; label: string; children: React.ReactNode }) {
  return (
    <div className="version-diff-cell" data-change={change}>
      <div className="version-diff-label">{label}</div>
      {children}
    </div>
  );
}

/** An entry in its row: the older version on the left, the newer on the right. */
function Row({ change, label, children }: { change: Change; label: string; children: React.ReactNode }) {
  const side = <Side change={change} label={label}>{children}</Side>;
  return (
    <div className="version-diff-row">
      {change === 'added' ? <div className="version-diff-cell" /> : side}
      {change === 'removed' ? <div className="version-diff-cell" /> : side}
    </div>
  );
}

/**
 * Side-by-side comparison of two workflow versions: what the newer one added,
 * removed or changed.
 */
const VersionDiff: React.FC<VersionDiffProps> = ({ versionA, versionB, diff, isOpen, onClose }) => {
  const { t } = useTranslation();

  if (!isOpen) return null;

  const addedNodes = diff.nodes?.added ?? [];
  const removedNodes = diff.nodes?.removed ?? [];
  const modifiedNodes = diff.nodes?.modified ?? [];
  const addedEdges = diff.edges?.added ?? [];
  const removedEdges = diff.edges?.removed ?? [];
  const modifiedEdges = diff.edges?.modified ?? [];
  const addedGroups = diff.groups?.added ?? [];
  const removedGroups = diff.groups?.removed ?? [];
  const modifiedGroups = diff.groups?.modified ?? [];
  const metaChanges = Object.entries(diff.meta_changes ?? {});
  const addedCount = addedNodes.length + addedEdges.length + addedGroups.length;
  const removedCount = removedNodes.length + removedEdges.length + removedGroups.length;
  const modifiedCount = modifiedNodes.length + modifiedEdges.length + modifiedGroups.length + metaChanges.length;
  const hasChanges = addedCount > 0 || removedCount > 0 || modifiedCount > 0;
  const entries: Array<{ change: Change; label: string; id: string; kind: string }> = [
    ...addedNodes.map(id => ({ change: 'added' as const, label: t('collab.versionDiffAddedNode'), id, kind: 'node' })),
    ...removedNodes.map(id => ({ change: 'removed' as const, label: t('collab.versionDiffRemovedNode'), id, kind: 'node' })),
    ...modifiedNodes.map(id => ({ change: 'modified' as const, label: t('collab.versionDiffModifiedNode'), id, kind: 'node' })),
    ...addedEdges.map(id => ({ change: 'added' as const, label: t('collab.versionDiffAddedEdge'), id, kind: 'edge' })),
    ...removedEdges.map(id => ({ change: 'removed' as const, label: t('collab.versionDiffRemovedEdge'), id, kind: 'edge' })),
    ...modifiedEdges.map(id => ({ change: 'modified' as const, label: t('collab.versionDiffModifiedEdge'), id, kind: 'edge' })),
    ...addedGroups.map(id => ({ change: 'added' as const, label: t('collab.versionDiffAddedGroup'), id, kind: 'group' })),
    ...removedGroups.map(id => ({ change: 'removed' as const, label: t('collab.versionDiffRemovedGroup'), id, kind: 'group' })),
    ...modifiedGroups.map(id => ({ change: 'modified' as const, label: t('collab.versionDiffModifiedGroup'), id, kind: 'group' })),
  ];

  return (
    <Dialog
      title={t('collab.versionDiffTitle')}
      onClose={onClose}
      width={700}
      className="collab-sheet version-diff"
    >
      <div className="version-diff-columns">
        <div>
          {versionA.name} <span>{t('collab.versionDiffChangedCount', { count: removedCount + modifiedCount })}</span>
        </div>
        <div>
          {versionB.name} <span>{t('collab.versionDiffChangedCount', { count: addedCount + modifiedCount })}</span>
        </div>
      </div>

      <div className="version-diff-list">
        {!hasChanges && <div className="collab-sheet-empty">{t('collab.versionDiffNoDifferences')}</div>}
        {entries.map(entry => (
          <Row key={`${entry.change}-${entry.kind}-${entry.id}`} change={entry.change} label={entry.label}>
            <code>{entry.id}</code>
          </Row>
        ))}
        {metaChanges.map(([key, change]) => (
          <div key={`meta-${key}`} className="version-diff-row">
            <Side change="modified" label={t('collab.versionDiffMetaBefore', { key })}>
              <pre>{JSON.stringify(change.before, null, 2)}</pre>
            </Side>
            <Side change="modified" label={t('collab.versionDiffMetaAfter', { key })}>
              <pre>{JSON.stringify(change.after, null, 2)}</pre>
            </Side>
          </div>
        ))}
      </div>

      <div className="version-diff-summary">
        <span data-change="added">{t('collab.versionDiffAddedCount', { count: addedCount })}</span>
        <span data-change="removed">{t('collab.versionDiffRemovedCount', { count: removedCount })}</span>
        <span data-change="modified">{t('collab.versionDiffModifiedCount', { count: modifiedCount })}</span>
      </div>
    </Dialog>
  );
};

export default VersionDiff;
