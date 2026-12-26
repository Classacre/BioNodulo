// The Issues panel: what would stop a run of the open workflow, and what
// stopped its last one, in six sections. Each row names the node (or the
// tool) and the problem; Locate brings the node on screen at its level, Fix
// does what can be done from here, and a failed node of the last run offers
// its log and its reason to copy.

import '../../styles/ux/issues.css';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import { CommandButton } from '../../commands/CommandButton';
import Icon from '../../components/ui/Icon';
import { useEnvironmentInstall } from '../../hooks/workflow/useDependencyInstall';
import { hostStatusAtom } from '../../state/runAtoms';
import { copyText } from '../runs/runDetail';
import {
  ISSUE_KINDS, issueSourcesAtom, issueSubgraphTitles, issueViewId, issuesAtom, optionalHostTools, type Issue, type IssueKind,
} from './issuesStore';
import '../../i18n/locales/en-surfaces/issues';

const SECTION_KEYS: Record<IssueKind, string> = {
  connection: 'issues.sections.connection',
  value: 'issues.sections.value',
  withdrawn: 'issues.sections.withdrawn',
  tools: 'issues.sections.tools',
  host: 'issues.sections.host',
  run: 'issues.sections.run',
};

function IssueRow({ issue, installing, place, sameReason }: {
  issue: Issue;
  installing: boolean;
  place: readonly string[];
  /** The row above gives the reason this step was withdrawn for. */
  sameReason: boolean;
}) {
  const { t } = useTranslation();
  const located = issueViewId(issue) !== null;
  const nodes = issue.neededBy?.join(', ');
  return (
    <li
      className={`issue-row${issue.stale ? ' is-stale' : ''}`}
      data-issue-id={issue.id}
      data-severity={issue.severity}
    >
      <p className="issue-text">
        <Icon name={issue.severity === 'blocker' ? 'warning' : 'info'} size={12} />
        <span>
          {issue.title && <strong className="issue-title">{issue.title}</strong>}{issue.title && ' '}
          <span className="issue-message">{sameReason ? t('issues.withdrawnToo') : t(issue.message.key, issue.message.values)}</span>
        </span>
      </p>
      {place.length > 0 && <p className="issue-meta">{t('issues.inSubgraph', { path: place.join(' › ') })}</p>}
      {nodes && <p className="issue-meta">{t('issues.neededBy', { nodes })}</p>}
      {/* A run's log holds the whole of what it said; why a step was withdrawn and what to do about a tool stand nowhere else, so they are not cut. */}
      {issue.detail && !sameReason && <p className={issue.kind === 'withdrawn' || issue.kind === 'tools' ? 'issue-meta' : 'issue-detail'}>{issue.detail}</p>}
      {issue.stale && <p className="issue-meta">{t('issues.run.stale')}</p>}
      <div className="issue-actions">
        {located && (
          <CommandButton
            commandId="issues.locate"
            args={{ nodeId: issue.nodeId, path: issue.path }}
            className="btn btn-sm"
            label={t('issues.locateTitle', { node: issue.title })}
          >
            <Icon name="target" size={12} /> {t('issues.locate')}
          </CommandButton>
        )}
        {issue.kind === 'run' && issue.runId && (
          <CommandButton commandId="runs.viewLog" args={{ runId: issue.runId, nodeId: issue.nodeId }} className="btn btn-sm">
            <Icon name="console" size={12} /> {t('issues.viewLog')}
          </CommandButton>
        )}
        {issue.kind === 'run' && issue.detail && (
          <button type="button" className="btn btn-sm" onClick={() => { void copyText(issue.detail ?? ''); }}>
            <Icon name="copy" size={12} /> {t('issues.copy')}
          </button>
        )}
        {issue.fix && (
          <CommandButton
            commandId={issue.fix.commandId}
            args={issue.fix.args}
            className="btn btn-sm btn-primary"
            disabled={installing && issue.kind === 'tools'}
          >
            {installing && issue.kind === 'tools'
              ? <><Icon name="spinner" size={12} /> {t('issues.installing')}</>
              : t(issue.fix.labelKey, issue.fix.args as Record<string, string> | undefined)}
          </CommandButton>
        )}
      </div>
    </li>
  );
}

export default function IssuesPanel({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation();
  const issues = useAtomValue(issuesAtom);
  const { workflow, objectInfo, hostChecks } = useAtomValue(issueSourcesAtom);
  const hostStatus = useAtomValue(hostStatusAtom);
  const installing = useEnvironmentInstall(workflow?.id) !== null;
  const optional = hostChecks ? optionalHostTools(hostStatus) : [];
  const sections = ISSUE_KINDS
    .map(kind => ({ kind, items: issues.filter(issue => issue.kind === kind) }))
    .filter(section => section.items.length > 0);

  return (
    <div className="rail-panel issues-panel">
      <div className="rail-panel-header">
        <span>{t('panels.issues')}</span>
        <button type="button" className="btn btn-icon" onClick={onClose} title={t('common.close')} aria-label={t('common.close')}>
          <Icon name="close" size={14} />
        </button>
      </div>
      <div className="rail-panel-body issues-body">
        {sections.length === 0 && (
          <p className="issues-empty" role="status"><Icon name="check" size={14} /> {t('issues.empty')}</p>
        )}
        {sections.map(({ kind, items }) => (
          <section key={kind} className="issues-section" data-kind={kind} aria-labelledby={`issues-section-${kind}`}>
            <h3 className="issues-section-title" id={`issues-section-${kind}`}>
              <span>{t(SECTION_KEYS[kind])}</span>
              <span className="issues-count">{items.length}</span>
            </h3>
            <ul className="issues-list">
              {items.map((issue, index) => (
                <IssueRow
                  key={issue.id}
                  issue={issue}
                  installing={installing}
                  place={issueSubgraphTitles(issue, workflow, objectInfo)}
                  sameReason={kind === 'withdrawn' && Boolean(issue.detail) && issue.detail === items[index - 1]?.detail}
                />
              ))}
            </ul>
            {kind === 'host' && optional.length > 0 && (
              <p className="issues-optional">{t('issues.host.optional', { tools: optional.join(', ') })}</p>
            )}
          </section>
        ))}
      </div>
    </div>
  );
}
