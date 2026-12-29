import { useMemo } from 'react';
import { useAtomValue } from 'jotai';
import type { TFunction } from 'i18next';
import { CommandButton } from '../../../commands/CommandButton';
import Icon from '../../ui/Icon';
import MiddlePath from './MiddlePath';
import ShowInFolderButton from './ShowInFolderButton';
import {
  copyText, hasStoredDetail, runDetailNodes, runNodeStateLabel, runSkipReasonLabel, useRunDetail, type RunDetailNode, type RunNodeState,
} from '../../../features/runs/runDetail';
import { runFiles } from '../../../features/runs/runFiles';
import { useOpenResult } from '../../../features/runFeedback/openResult';
import { fileName } from '../../../features/runFeedback/runResults';
import { canvasRunScopeAtom } from '../../../state/runs';
import type { ObjectInfo, RunRecord } from '../../../types';
import { previewKindForPath } from '../../../utils/nodePreview';
import { nodeTitle, type NodeNaming } from '../../../utils/runDisplay';
import { formatDuration } from '../../../utils/runTime';
import '../../../styles/ux/runs.css';
import '../../../i18n/locales/en-surfaces/runDetail';
import '../../../i18n/locales/en-surfaces/runFeedback';

const STATE_ICONS: Record<RunNodeState, string> = {
  pending: 'clock',
  running: 'spinner',
  stopping: 'spinner',
  cached: 'check',
  completed: 'check',
  error: 'warning',
  skipped: 'minus',
  notRun: 'minus',
};


function stateIcon(node: RunDetailNode): string {
  if (node.skipReason === 'bypassed') return 'bypass';
  if (node.skipReason === 'muted') return 'mute';
  return STATE_ICONS[node.state];
}

/** The node's state as a word, and the tag shown beside its name (cached, bypassed, stopping...). */
function stateWords(node: RunDetailNode, t: TFunction): { label: string; tag: string | null } {
  const label = runNodeStateLabel(t, node.state);
  if (node.state === 'skipped' && node.skipReason) return { label, tag: runSkipReasonLabel(t, node.skipReason) };
  if (node.state === 'cached' || node.state === 'stopping' || node.state === 'notRun') return { label, tag: label };
  return { label, tag: null };
}

function BypassNote({ node, t }: { node: RunDetailNode; t: TFunction }) {
  const passed = Object.entries(node.passed ?? {});
  if (node.skipReason !== 'bypassed') return null;
  return (
    <div className="run-detail-note">
      {passed.length > 0
        ? <div>{t('runDetail.bypassPassed', { pairs: passed.map(([output, input]) => `${output} ← ${input}`).join(', ') })}</div>
        : <div>{node.whyNothingPassed ? t('runDetail.bypassNothingBecause', { reason: node.whyNothingPassed }) : t('runDetail.bypassNothing')}</div>}
      {node.emptyOutputs && node.emptyOutputs.length > 0 && (
        <div>{t('runDetail.bypassEmpty', { outputs: node.emptyOutputs.join(', ') })}</div>
      )}
    </div>
  );
}

/**
 * What one run did: its nodes in execution order with status and duration,
 * the reason of a failed node with the way to it and to its log, what bypassed
 * nodes passed on and what mutes and bypasses kept from running, the files of
 * each node and the folder they are in.
 */
export default function RunDetail({ run, id, names, objectInfo, outputFolder, t, locale }: {
  run: RunRecord;
  id: string;
  /** Node titles and types of the open tabs, for nodes the run's own workflow does not name. */
  names?: ReadonlyMap<string, NodeNaming>;
  objectInfo?: ObjectInfo;
  /** False where runs have no folder on this computer (the hosted editor). */
  outputFolder: boolean;
  t: TFunction;
  locale?: string;
}) {
  const { detail, failed: detailFailed, retry } = useRunDetail(run);
  const scope = useAtomValue(canvasRunScopeAtom);
  const openResult = useOpenResult();
  const nodes = useMemo(() => runDetailNodes(run, detail), [run, detail]);
  // Of an older run only the summary is listed: its outputs are in the stored record.
  const ownOutputs = [run.node_outputs, run.previews, run.artifacts].some(kept => Object.keys(kept ?? {}).length > 0);
  const files = useMemo(() => runFiles(
    ownOutputs || !detail ? run : { node_outputs: detail.outputs, previews: detail.previews, artifacts: detail.artifacts },
    nodes.map(node => node.nodeId),
  ), [ownOutputs, run, detail, nodes]);

  const name = (nodeId: string, type?: string) => nodeTitle(nodeId, {
    naming: detail?.naming.get(nodeId) ?? names?.get(nodeId), type, objectInfo,
  });
  const typeOf = new Map(nodes.map(node => [node.nodeId, node.type]));
  const titleOf = (nodeId: string) => name(nodeId, typeOf.get(nodeId));

  // Show node frames a node of the open tab, and only when the run came from it.
  const workflow = scope.workflow;
  const sameWorkflow = Boolean(workflow) && (!run.workflow_id || run.workflow_id === workflow?.id);
  const onCanvas = (nodeId: string) => sameWorkflow && Boolean(workflow?.nodes.some(node => node.id === nodeId));

  const runDir = outputFolder ? detail?.runDir : undefined;

  return (
    <div className="run-detail" id={id}>
      {nodes.length === 0
        ? !detailFailed && (
          <div className="run-detail-empty">
            {!detail && hasStoredDetail(run) ? t('runDetail.loading') : t('runDetail.noNodes')}
          </div>
        )
        : (
          <ol className="run-detail-nodes" aria-label={t('runDetail.nodesLabel')}>
            {nodes.map(node => {
              const words = stateWords(node, t);
              const title = name(node.nodeId, node.type);
              return (
                <li key={node.nodeId} className={`run-detail-node is-${node.state}`}>
                  <div className="run-detail-node-row">
                    <span className={`run-detail-node-icon is-${node.state}`} role="img" aria-label={words.label} title={words.label}>
                      <Icon name={stateIcon(node)} size={12} />
                    </span>
                    <span className="run-detail-node-title" title={node.nodeId}>{title}</span>
                    {words.tag && <span className="run-detail-tag">{words.tag}</span>}
                    {node.durationMs !== null && (
                      <span className="run-detail-node-duration">{formatDuration(node.durationMs, locale)}</span>
                    )}
                  </div>
                  {node.state === 'error' && (
                    <div className="run-detail-failure">
                      {node.error && <pre className="run-detail-reason">{node.error}</pre>}
                      <div className="run-detail-actions">
                        {node.error && (
                          <button type="button" className="btn btn-sm" onClick={() => { void copyText(node.error ?? ''); }}>
                            <Icon name="copy" size={12} /> {t('runDetail.copyReason')}
                          </button>
                        )}
                        <CommandButton
                          commandId="runs.showNode"
                          args={{ nodeId: node.nodeId }}
                          className="btn btn-sm"
                          disabled={!onCanvas(node.nodeId)}
                          label={onCanvas(node.nodeId) ? t('runDetail.showNodeTitle', { node: title }) : t('runDetail.openWorkflowToLocate')}
                        >
                          <Icon name="target" size={12} /> {t('runDetail.showNode')}
                        </CommandButton>
                        <CommandButton
                          commandId="runs.viewLog"
                          args={{ runId: run.run_id, nodeId: node.nodeId }}
                          className="btn btn-sm"
                          label={t('runDetail.viewLogTitle', { node: title })}
                        >
                          <Icon name="console" size={12} /> {t('runDetail.viewLog')}
                        </CommandButton>
                        {!onCanvas(node.nodeId) && <span className="run-detail-hint">{t('runDetail.openWorkflowToLocate')}</span>}
                      </div>
                    </div>
                  )}
                  <BypassNote node={node} t={t} />
                </li>
              );
            })}
          </ol>
        )}

      {detail && detail.warnings.length > 0 && (
        <ul className="run-detail-warnings" aria-label={t('runDetail.warningsLabel')}>
          {detail.warnings.map(warning => {
            const params = {
              node: titleOf(warning.nodeId),
              outputs: warning.emptyOutputs.length > 0 ? warning.emptyOutputs.join(', ') : t('runDetail.itsOutputs'),
            };
            return (
              <li key={warning.nodeId} className="run-detail-warning">
                <Icon name="warning" size={12} />
                <span>
                  {warning.cause === 'muted' ? t('runDetail.warningMuted', params)
                    : warning.cause === 'bypassed' ? t('runDetail.warningBypassed', params)
                      : t('runDetail.warningEmptied', params)}
                  {warning.skippedNodes.length > 0 && (
                    <> {t('runDetail.warningSkipped', { nodes: warning.skippedNodes.map(titleOf).join(', ') })}</>
                  )}
                </span>
              </li>
            );
          })}
        </ul>
      )}

      {detail && detail.missing.length > 0 && (
        <ul className="run-detail-warnings" aria-label={t('runDetail.missingLabel')}>
          {detail.missing.map(({ nodeId, message }) => (
            <li key={`${nodeId}\n${message}`} className="run-detail-warning">
              <Icon name="warning" size={12} />
              <span>{titleOf(nodeId)}: {message}</span>
            </li>
          ))}
        </ul>
      )}

      {files.length > 0 && (
        <dl className="run-detail-outputs" aria-label={t('runDetail.outputsLabel')}>
          {files.map(({ nodeId, files: left }) => (
            <div key={nodeId} className="run-detail-files">
              <dt title={nodeId}>{titleOf(nodeId)}</dt>
              <dd>
                {left.map(({ path, preview }) => (
                  <button
                    key={path}
                    type="button"
                    className="run-detail-chip"
                    title={t('runFeedback.openPreview', { path })}
                    onClick={() => openResult({ runId: run.run_id, nodeId, path, retry: run.preview_retries?.[nodeId] }, preview)}
                  >
                    <Icon name={previewKindForPath(path) === 'image' ? 'image' : 'file'} size={12} /><span>{fileName(path)}</span>
                  </button>
                ))}
              </dd>
            </div>
          ))}
        </dl>
      )}

      {runDir && (
        <div className="run-detail-folder">
          <span className="run-detail-folder-label">{t('runDetail.outputFolder')}</span>
          <MiddlePath className="run-detail-folder-path" path={runDir} />
          <span className="run-detail-folder-actions">
            <button type="button" className="btn btn-sm" onClick={() => { void copyText(runDir); }}>
              <Icon name="copy" size={12} /> {t('common.copy')}
            </button>
            <ShowInFolderButton path={runDir} />
          </span>
        </div>
      )}

      {detailFailed && (
        <div className="run-detail-load-error" role="alert">
          <span>{t('runDetail.loadFailed')}</span>
          <button type="button" className="btn btn-sm" onClick={retry}>{t('common.retry')}</button>
        </div>
      )}
    </div>
  );
}
