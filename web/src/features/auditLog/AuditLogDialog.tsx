// "Audit log": what was done to the open workflow, by whom, newest first, and
// what an AI did told apart. The same dialog for a workflow in the cloud (also
// inside a chat), on this computer and in a session at somebody else's
// (auditStores.ts). Loaded the first time it opens.

import '../../styles/ux/versions.css';
import '../../styles/ux/audit-log.css';
import { Fragment, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import { CommandButton } from '../../commands/CommandButton';
import Dialog from '../../components/ui/Dialog';
import Icon from '../../components/ui/Icon';
import { logError } from '../../state/logging';
import type { ObjectInfo, Workflow } from '../../types';
import { saveToFile } from '../../utils';
import { locateNode } from '../issues/locateNode';
import { byDay, dayName } from '../versions/byDay';
import { shownEntries, withPage, type ShownEntry, type WorkflowAudit } from './auditEntries';
import { auditOf } from './auditStores';
import { appName, linesOf, notesOf, stepName, toCsv, whoName, type Line } from './auditText';
import type { StepRef } from './workflowChanges';
import '../../i18n/locales/en-surfaces/auditLog';

/** The list is read again this often, while it is on screen: an AI or a colleague works on. */
const READ_AGAIN_MS = 10_000;
/** So many names or lines are shown whole; of a longer list the first three. */
const SHOWN_WHOLE = 4;
const SHOWN_FIRST = 3;

const NONE_TO_SHOW = { unsaved: 'auditLog.notSavedYet', guest: 'auditLog.ofTheTeam', ended: 'auditLog.sessionEnded' } as const;

interface AuditLogDialogProps {
  /** The open workflow as last drawn. */
  workflow: Workflow;
  objectInfo: ObjectInfo;
  /** Opens on what an AI did. */
  assistantOnly?: boolean;
  onClose: () => void;
}

function cutList<T>(list: readonly T[], open: boolean): { shown: readonly T[]; left: number } {
  return open || list.length <= SHOWN_WHOLE ? { shown: list, left: 0 } : { shown: list.slice(0, SHOWN_FIRST), left: list.length - SHOWN_FIRST };
}

/** Where the steps and the settings go in a sentence that is translated around them. */
const PLACES = { steps: '{steps}', settings: '{settings}' };

export default function AuditLogDialog({ workflow, objectInfo, assistantOnly = false, onClose }: AuditLogDialogProps) {
  const { t, i18n } = useTranslation();
  const [kept] = useState(() => auditOf(workflow.id ?? ''));
  const { read } = kept;
  const [assistant, setAssistant] = useState(assistantOnly);
  const [log, setLog] = useState<WorkflowAudit | null>(null);
  const [failed, setFailed] = useState(false);

  // Only the newest answer counts, and none after the dialog closed.
  const asked = useRef(0);
  const readingOlder = useRef(false);
  const load = useCallback(async (before?: string) => {
    if (!read) return;
    const turn = asked.current += 1;
    readingOlder.current = before !== undefined;
    try {
      const page = await read({ before, assistant });
      if (turn !== asked.current) return;
      setLog(held => withPage(held, page, before !== undefined));
      setFailed(false);
    } catch (error) {
      if (turn !== asked.current) return;
      logError('auditLog.read', error);
      setFailed(true);
    } finally {
      if (turn === asked.current) readingOlder.current = false;
    }
  }, [read, assistant]);
  useEffect(() => {
    void load();
    const timer = window.setInterval(() => {
      // Older entries the person asked for come first.
      if (document.visibilityState !== 'hidden' && !readingOlder.current) void load();
    }, READ_AGAIN_MS);
    return () => {
      asked.current += 1;
      window.clearInterval(timer);
    };
  }, [load]);

  const entries = useMemo(() => shownEntries(log?.entries ?? [], log?.next === null), [log]);
  const choose = (onlyAi: boolean) => {
    if (onlyAi === assistant) return;
    setAssistant(onlyAi);
    setLog(null);
    setFailed(false);
  };
  const goTo = (step: StepRef) => {
    void locateNode({ nodeId: step.id });
    onClose();
  };
  const older = log?.next;

  return (
    <Dialog
      title={t('auditLog.title')}
      onClose={onClose}
      placement="side"
      width={380}
      className="collab-sheet versions-sheet audit-sheet"
      header={read && (
        <>
          <p>{t('auditLog.intro')}</p>
          <div className="audit-tools">
            <div className="audit-choice" role="group" aria-label={t('auditLog.show')}>
              {[false, true].map(onlyAi => (
                <button key={String(onlyAi)} type="button" className="btn btn-sm" aria-pressed={assistant === onlyAi} onClick={() => choose(onlyAi)}>
                  {onlyAi && <Icon name="wand" size={12} />}
                  {t(onlyAi ? 'auditLog.aiOnly' : 'auditLog.all')}
                </button>
              ))}
            </div>
            <CommandButton commandId="workflow.versions" className="btn btn-sm">{t('auditLog.compare')}</CommandButton>
            <button
              type="button"
              className="btn btn-sm"
              disabled={entries.length === 0}
              onClick={() => saveToFile(toCsv(entries, objectInfo, t, i18n.language), `audit-${workflow.id}.csv`, 'text/csv')}
            >
              {t('auditLog.exportCsv')}
            </button>
          </div>
        </>
      )}
    >
      {failed && (
        <div className="collab-sheet-error versions-problem" role="alert">
          <span>{t('auditLog.loadFailed')}</span>
          <button type="button" className="btn btn-sm" onClick={() => { setFailed(false); void load(); }}>{t('common.retry')}</button>
        </div>
      )}
      <div className="version-list" aria-busy={read !== null && log === null && !failed}>
        {!read && <div className="collab-sheet-empty">{t(NONE_TO_SHOW[kept.why])}</div>}
        {read && log === null && !failed && <div className="collab-sheet-empty" role="status">{t('auditLog.loading')}</div>}
        {log?.entries.length === 0 && !older && <div className="collab-sheet-empty">{t(assistant ? 'auditLog.emptyAi' : 'auditLog.empty')}</div>}
        {byDay(entries, entry => entry.at).map(({ day, entries: ofDay }) => (
          <section key={day.toDateString()} aria-label={dayName(day, i18n.language, t)}>
            <h3 className="version-day">{dayName(day, i18n.language, t)}</h3>
            <ul>
              {ofDay.map(entry => (
                <Entry key={entry.id} entry={entry} workflow={workflow} objectInfo={objectInfo} language={i18n.language} t={t} onGoTo={goTo} />
              ))}
            </ul>
          </section>
        ))}
        {older && (
          <div className="audit-older">
            <button type="button" className="btn btn-sm" onClick={() => { void load(older); }}>{t('auditLog.older')}</button>
          </div>
        )}
      </div>
    </Dialog>
  );
}

function Entry({ entry, workflow, objectInfo, language, t, onGoTo }: {
  entry: ShownEntry; workflow: Workflow; objectInfo: ObjectInfo; language: string; t: TFunction; onGoTo: (step: StepRef) => void;
}) {
  const [open, setOpen] = useState(false);
  const row = useRef<HTMLLIElement>(null);
  const openRest = () => {
    setOpen(true);
    // The button that was pressed goes.
    row.current?.focus();
  };
  const time = new Intl.DateTimeFormat(language, { timeStyle: 'short' });
  const [from, to] = [time.format(new Date(entry.since)), time.format(new Date(entry.at))];
  const list = new Intl.ListFormat(language);
  const more = (left: number) => (
    <button type="button" className="audit-more" onClick={openRest}>{t('auditLog.more', { count: left })}</button>
  );

  /** "A, B and 3 more" in the person's language, each name drawn as it is given. */
  const listed = (names: readonly ReactNode[]): ReactNode => {
    const { shown, left } = cutList(names, open);
    const drawn = left > 0 ? [...shown, more(left)] : shown;
    let index = 0;
    return list.formatToParts(drawn.map(() => '-')).map((part, at) => (
      <Fragment key={at}>{part.type === 'element' ? drawn[index++] : part.value}</Fragment>
    ));
  };
  const step = (ref: StepRef) => {
    const name = stepName(ref, objectInfo, t);
    if (!workflow.nodes.some(node => node.id === ref.id && node.type === ref.type)) return <strong>{name}</strong>;
    return <button type="button" className="audit-step" title={t('auditLog.goTo', { name })} onClick={() => onGoTo(ref)}>{name}</button>;
  };
  const sentence = ({ key, steps = [], settings = [], values }: Line) => (
    t(key, { ...values, ...PLACES }).split(/(\{steps\}|\{settings\})/).map((part, at) => (
      <Fragment key={at}>
        {part === PLACES.steps ? listed(steps.map(step)) : part === PLACES.settings ? listed(settings) : part}
      </Fragment>
    ))
  );

  const lines = linesOf(entry, objectInfo, t);
  const { shown, left } = cutList(lines, open);
  return (
    <li ref={row} tabIndex={-1} className="audit-entry" data-assistant={entry.assistant || undefined}>
      <div className="audit-who">
        {entry.assistant ? (
          <>
            <span className="audit-ai">
              <Icon name="wand" size={12} />
              {/* The name of an app alone does not say that it is an AI. */}
              {entry.app !== null && <span className="audit-ai-word">{t('auditLog.ai')} </span>}
              {appName(entry.app, t)}
            </span>
            {(entry.person || entry.mine) && (
              <span className="audit-for">{entry.person ? t('auditLog.for', { name: entry.person }) : t('auditLog.forYou')}</span>
            )}
          </>
        ) : (
          <>
            <span className="audit-person">{whoName(entry, t)}</span>
            {entry.app !== null && <span className="audit-for">{t('auditLog.inApp', { app: appName(entry.app, t) })}</span>}
          </>
        )}
        <time dateTime={entry.at}>{from === to ? to : `${from} – ${to}`}</time>
      </div>
      {shown.map((line, at) => <p key={at}>{sentence(line)}</p>)}
      {left > 0 && (
        <p><button type="button" className="audit-more" onClick={openRest}>{t('auditLog.moreLines', { count: left })}</button></p>
      )}
      {notesOf(entry).map(key => <p key={key} className="audit-note">{t(key)}</p>)}
    </li>
  );
}
