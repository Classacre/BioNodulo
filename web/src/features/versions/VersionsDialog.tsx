// "Versions": the states the open workflow had before, newest first, with who
// made them and when. Each can be compared with the workflow as it is now,
// restored, named and deleted, and the workflow can be kept as it is under a
// name. The same dialog for a workflow in the cloud, on this computer and in
// a session at somebody else's (versionStores.ts). Loaded the first time it opens.

import '../../styles/ux/versions.css';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { getDefaultStore } from 'jotai';
import { useTranslation } from 'react-i18next';
import type { WorkflowVersion } from '@bionodulo/contract';
import Dialog from '../../components/ui/Dialog';
import Icon from '../../components/ui/Icon';
import { cloudConfigAtom } from '../../state/appAtoms';
import { collabRoom } from '../../state/collabSession';
import { confirmDialog, promptDialog } from '../../state/dialogs';
import { logError } from '../../state/logging';
import { toast } from '../../state/notifications';
import type { ObjectInfo, Workflow } from '../../types';
import { VersionDiff } from './VersionDiff';
import { VersionRefusedError, versionsOf } from './versionStores';
import '../../i18n/locales/en-surfaces/versions';

/** As many versions with a name as a workflow may have (both servers say so too). */
const NAMED_KEPT = 100;
const MAX_NAME = 120;

interface VersionsDialogProps {
  /** The open workflow as last drawn. */
  workflow: Workflow;
  objectInfo: ObjectInfo;
  onClose: () => void;
}

/** The versions by the day they are from, in the order of the list. */
function byDay(versions: readonly WorkflowVersion[]): Array<{ day: Date; versions: WorkflowVersion[] }> {
  const days: Array<{ day: Date; versions: WorkflowVersion[] }> = [];
  for (const version of versions) {
    const day = new Date(version.savedAt);
    const last = days[days.length - 1];
    if (last?.day.toDateString() === day.toDateString()) last.versions.push(version);
    else days.push({ day, versions: [version] });
  }
  return days;
}

const NONE_TO_SHOW = { unsaved: 'versions.notSavedYet', guest: 'versions.ofTheTeam', ended: 'versions.sessionEnded' } as const;

export default function VersionsDialog({ workflow, objectInfo, onClose }: VersionsDialogProps) {
  const { t, i18n } = useTranslation();
  const id = workflow.id ?? '';
  const [kept] = useState(() => versionsOf(id));
  const { store } = kept;
  const readOnly = store !== null && kept.readOnly;
  const inCloud = Boolean(getDefaultStore().get(cloudConfigAtom)?.editorMode);
  const [versions, setVersions] = useState<readonly WorkflowVersion[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [working, setWorking] = useState(false);
  const [compared, setCompared] = useState<{ version: WorkflowVersion; held: Record<string, unknown> } | null>(null);

  const format = useMemo(() => ({
    time: new Intl.DateTimeFormat(i18n.language, { timeStyle: 'short' }),
    day: new Intl.DateTimeFormat(i18n.language, { weekday: 'long', day: 'numeric', month: 'long' }),
    year: new Intl.DateTimeFormat(i18n.language, { dateStyle: 'long' }),
    both: new Intl.DateTimeFormat(i18n.language, { dateStyle: 'medium', timeStyle: 'short' }),
  }), [i18n.language]);
  const dayName = (day: Date) => {
    const today = new Date();
    const yesterday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1);
    if (day.toDateString() === today.toDateString()) return t('versions.today');
    if (day.toDateString() === yesterday.toDateString()) return t('versions.yesterday');
    return (day.getFullYear() === today.getFullYear() ? format.day : format.year).format(day);
  };
  const when = (version: WorkflowVersion) => format.both.format(new Date(version.savedAt));
  const nameOf = (version: WorkflowVersion) => version.name ?? t('versions.automatic');

  /** What went wrong, in the person's words; `otherwise` when nothing more is known. */
  const explain = useCallback((scope: string, error: unknown, otherwise: string) => {
    logError(`versions.${scope}`, error);
    if (error instanceof VersionRefusedError) {
      setProblem(t(error.reason === 'moved' ? 'versions.refusedMoved' : error.reason === 'gone' ? 'versions.refusedGone' : 'versions.refusedNames', { count: NAMED_KEPT }));
    } else if (inCloud && !navigator.onLine) setProblem(t('versions.offline'));
    else setProblem(error instanceof TypeError ? t('versions.noAnswer') : otherwise);
  }, [t, inCloud]);

  // Only the newest answer counts, and none after the dialog closed.
  const asked = useRef(0);
  const load = useCallback(async () => {
    if (!store) return;
    const turn = asked.current += 1;
    try {
      const list = await store.list();
      if (turn !== asked.current) return;
      setVersions(list);
      setProblem(null);
    } catch (error) {
      if (turn === asked.current) explain('list', error, t('versions.listFailed'));
    }
  }, [store, explain, t]);
  useEffect(() => {
    void load();
    window.addEventListener('online', load);
    return () => {
      asked.current += 1;
      window.removeEventListener('online', load);
    };
  }, [load]);

  /** One thing at a time: runs it, then reads the list again, unless the dialog is about to close. Whether it was done. */
  const run = async (scope: string, work: () => Promise<unknown>, failed: string, closing = false): Promise<boolean> => {
    if (working) return false;
    setWorking(true);
    setProblem(null);
    try {
      await work();
      if (!closing) await load();
      return true;
    } catch (error) {
      const gone = error instanceof VersionRefusedError && error.reason === 'gone';
      if (gone) await load();
      explain(scope, error, failed);
      return false;
    } finally {
      setWorking(false);
    }
  };

  const askName = async (title: string, confirmLabel: string, defaultValue: string) => {
    const name = await promptDialog({
      title, message: t('versions.nameMessage'), inputLabel: t('versions.nameLabel'), confirmLabel, defaultValue,
    });
    return name?.trim().slice(0, MAX_NAME).trim() || null;
  };
  const noPlaceForAName = () => {
    if ((versions ?? []).filter(version => version.name !== null).length < NAMED_KEPT) return false;
    setProblem(t('versions.refusedNames', { count: NAMED_KEPT }));
    return true;
  };

  const save = async () => {
    if (!store || noPlaceForAName()) return;
    const name = await askName(t('versions.save'), t('common.save'), format.both.format(new Date()));
    if (name) await run('save', () => store.save(name), t('versions.saveFailed'));
  };
  const rename = async (version: WorkflowVersion) => {
    if (!store || (version.name === null && noPlaceForAName())) return;
    const name = await askName(t(version.name === null ? 'versions.giveName' : 'versions.rename'), t('common.save'), version.name ?? when(version));
    if (name && name !== version.name) await run('rename', () => store.rename(version.id, name), t('versions.renameFailed'));
  };
  const remove = async (version: WorkflowVersion) => {
    const ok = store && await confirmDialog({
      title: t('versions.deleteTitle'),
      message: t('versions.deleteMessage', { name: nameOf(version), time: when(version) }),
      confirmLabel: t('common.delete'),
      tone: 'danger',
    });
    if (ok) await run('delete', () => store.remove(version.id), t('versions.deleteFailed'));
  };
  const compare = (version: WorkflowVersion) => store && run('read', async () => {
    setCompared({ version, held: await store.read(version.id) });
  }, t('versions.readFailed'));
  const restore = async (version: WorkflowVersion) => {
    // Undo takes a restore back; the others in a session did not ask for it.
    const ok = store && (!collabRoom.current?.othersPresent() || await confirmDialog({
      title: t('versions.restoreSharedTitle'), message: t('versions.restoreSharedMessage'), confirmLabel: t('versions.restore'), tone: 'warning',
    }));
    if (!ok) return;
    let changed = true;
    setCompared(null);
    if (!await run('restore', async () => { changed = await store.restore(version.id); }, t('versions.restoreFailed'), true)) return;
    onClose();
    if (changed) toast.success(t('versions.restored', { time: when(version) }), { message: t('versions.restoredMessage') });
    else toast.info(t('versions.sameAlready'));
  };

  return (
    <>
      <Dialog
        title={t('versions.title')}
        onClose={onClose}
        placement="side"
        width={380}
        className="collab-sheet versions-sheet"
        header={store && (
          <>
            <p>{t(inCloud ? 'versions.introCloud' : 'versions.intro')}</p>
            {readOnly ? <p>{t('versions.readOnly')}</p> : (
              <button type="button" className="btn btn-sm" onClick={() => { void save(); }} disabled={working || versions === null}>
                <Icon name="plus" size={13} />
                {t('versions.save')}
              </button>
            )}
          </>
        )}
      >
        {problem && (
          <div className="collab-sheet-error versions-problem" role="alert">
            <span>{problem}</span>
            {versions === null && (
              <button type="button" className="btn btn-sm" onClick={() => { setProblem(null); void load(); }}>{t('common.retry')}</button>
            )}
          </div>
        )}
        <div className="version-list" aria-busy={working || (store !== null && versions === null && !problem)}>
          {!store && <div className="collab-sheet-empty">{t(NONE_TO_SHOW[kept.why])}</div>}
          {store && versions === null && !problem && <div className="collab-sheet-empty" role="status">{t('versions.loading')}</div>}
          {versions?.length === 0 && <div className="collab-sheet-empty">{t('versions.none')}</div>}
          {byDay(versions ?? []).map(group => (
            <section key={group.versions[0].id} aria-label={dayName(group.day)}>
              <h3 className="version-day">{dayName(group.day)}</h3>
              <ul>
                {group.versions.map(version => (
                  <li key={version.id} className="version-row">
                    <div className="version-head">
                      <span className={`version-kind${version.name === null ? '' : ' is-named'}`}>
                        <Icon name={version.name === null ? 'clock' : 'star'} size={13} />
                      </span>
                      <div className="version-text">
                        <div className="version-name">{nameOf(version)}</div>
                        <div className="version-meta">
                          <time dateTime={version.savedAt} title={when(version)}>{format.time.format(new Date(version.savedAt))}</time>
                          {version.savedBy && <span>{version.savedBy}</span>}
                          <span>{t('versions.nodes', { count: version.nodeCount })}, {t('versions.links', { count: version.edgeCount })}</span>
                        </div>
                      </div>
                    </div>
                    <div className="version-actions">
                      <button type="button" className="btn btn-sm" disabled={working} onClick={() => { void compare(version); }}>
                        {t('versions.compare')}
                      </button>
                      {!readOnly && (
                        <>
                          <button type="button" className="btn btn-sm" disabled={working} onClick={() => { void restore(version); }}>
                            {t('versions.restore')}
                          </button>
                          <span className="version-actions-end">
                            <button
                              type="button"
                              className="btn btn-sm"
                              disabled={working}
                              title={t(version.name === null ? 'versions.giveName' : 'versions.rename')}
                              aria-label={t(version.name === null ? 'versions.giveName' : 'versions.rename')}
                              onClick={() => { void rename(version); }}
                            >
                              <Icon name="edit" size={13} />
                            </button>
                            <button
                              type="button"
                              className="btn btn-sm is-danger"
                              disabled={working}
                              title={t('common.delete')}
                              aria-label={t('common.delete')}
                              onClick={() => { void remove(version); }}
                            >
                              <Icon name="trash" size={13} />
                            </button>
                          </span>
                        </>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      </Dialog>

      {compared && (
        <VersionDiff
          name={nameOf(compared.version)}
          time={when(compared.version)}
          held={compared.held}
          workflow={workflow}
          objectInfo={objectInfo}
          onRestore={readOnly ? undefined : () => { void restore(compared.version); }}
          onClose={() => setCompared(null)}
        />
      )}
    </>
  );
}
