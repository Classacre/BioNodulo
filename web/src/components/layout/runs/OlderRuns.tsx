import { useEffect, useRef, useState } from 'react';
import type { TFunction } from 'i18next';
import { hasOlderRuns, isFinishedLocalRun, readOlderRuns, readRunById } from '../../../features/runs/olderRuns';
import type { RevealRunRequest } from '../../../features/runs/runDetail';
import { useOlderRuns } from '../../../features/runs/useOlderRuns';
import { logError } from '../../../state/logging';
import { toast } from '../../../state/notifications';
import { useRuns } from '../../../state/runs';
import '../../../styles/ux/runs.css';
import '../../../i18n/locales/en-surfaces/runsDrawer';

// A run is asked for once per request, and not again by a panel opened later.
let askedSeq = 0;

/**
 * The end of the run list where the engine keeps more finished runs than it
 * lists: a button that adds the next older ones, and what came of it. Shows
 * nothing when every stored run is listed.
 */
export default function OlderRuns({ filtered, wantedRun, onWantedRunSettled, t }: {
  /** A filter or a search is on; it covers only the runs listed so far. */
  filtered: boolean;
  /** A run that is asked for and not listed: it is read by its id. */
  wantedRun: RevealRunRequest | null;
  /** The run could not be listed, so the panel's own request is closed with it. */
  onWantedRunSettled: (seq: number) => void;
  t: TFunction;
}) {
  const runs = useRuns();
  const older = useOlderRuns();
  const hasFinished = older.length > 0 || runs.some(isFinishedLocalRun);
  const [more, setMore] = useState(false);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const [message, setMessage] = useState('');
  const seen = useRef(new Set<string>());
  // The newest question whether there are older runs; an answer to an earlier one is dropped.
  const question = useRef(0);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const statusRef = useRef<HTMLDivElement>(null);
  const moveFocus = useRef(false);

  // Asked again when the history arrives after the panel was opened, and when it was cleared.
  useEffect(() => {
    question.current += 1;
    const asked = question.current;
    if (!hasFinished) {
      setMore(false);
      setFailed(false);
      setMessage('');
    }
    // Nobody asked for anything yet, so a failure is not worth a message.
    hasOlderRuns().then(
      answer => { if (question.current === asked) setMore(answer); },
      err => logError('runs.older.check', err),
    );
  }, [hasFinished]);

  // askedSeq keeps this panel from asking twice; the panel's own request stays
  // open until it is settled, so the row can still be brought into view when
  // the run turns up. When it cannot be read, the panel settles the request:
  // otherwise a later page would clear the filter and the search with no press.
  useEffect(() => {
    if (!wantedRun || wantedRun.seq <= askedSeq) return;
    askedSeq = wantedRun.seq;
    const { seq, runId, where } = wantedRun;
    setFailed(false);
    // The local engine knows nothing of a cloud run; it is not asked for one.
    if (where === 'cloud') {
      toast.info(t('runsDrawer.older.goneCloud'));
      onWantedRunSettled(seq);
      return;
    }
    void readRunById(runId).then(outcome => {
      if (outcome === 'gone') toast.info(t(where === 'local' ? 'runsDrawer.older.gone' : 'runsDrawer.older.goneUnknown'));
      if (outcome !== 'shown') onWantedRunSettled(seq);
      setFailed(outcome === 'failed');
    });
  }, [wantedRun, onWantedRunSettled, t]);

  const showOlder = async () => {
    if (loading) return;
    setLoading(true);
    setFailed(false);
    setMessage('');
    try {
      const page = await readOlderRuns(seen.current);
      if (page) {
        question.current += 1;
        // The button goes with the last page and must not take the focus with it.
        moveFocus.current = !page.more && document.activeElement === buttonRef.current;
        setMore(page.more);
        setMessage([
          ...(page.added > 0 ? [t('runsDrawer.older.added', { count: page.added })] : []),
          ...(page.more ? [] : [t('runsDrawer.older.all')]),
        ].join(' '));
      }
    } catch (err) {
      logError('runs.older.read', err);
      setFailed(true);
    }
    setLoading(false);
  };

  useEffect(() => {
    if (!moveFocus.current) return;
    moveFocus.current = false;
    statusRef.current?.focus();
  }, [more]);

  if (!more && !message && !failed) return null;
  return (
    <div className="runs-older">
      {filtered && more && <div className="runs-older-note">{t('runsDrawer.older.filterNote')}</div>}
      {more && (
        <button ref={buttonRef} type="button" className="btn btn-sm btn-ghost" aria-busy={loading} onClick={() => { void showOlder(); }}>
          {loading ? t('runsDrawer.older.loading') : t('runsDrawer.older.show')}
        </button>
      )}
      <div ref={statusRef} role="status" tabIndex={-1}>{message}</div>
      {failed && <div className="runs-older-failed" role="alert">{t('runsDrawer.older.failed')}</div>}
    </div>
  );
}
