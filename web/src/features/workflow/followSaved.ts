// The open tab of the hosted editor follows its saved workflow, and the cloud
// runs of its team, while somebody can see it. ChatGPT, a colleague or another
// window of this person change them, and nothing tells the editor so: it asks
// the website whether anything moved (one light question, the pulse), and
// reads the workflow or the runs only when it did. In a browser tab and inside
// a chat alike. Loaded with the first workflow (useFollowSaved).
//
// It asks every 8 seconds, more seldom once nobody has touched the editor and
// nothing has changed for 10 minutes, and an hour later not at all, but in a
// chat, where the person works by typing to the assistant. A tab that is
// opened, a window that comes back and a hand on the editor after such a pause
// ask at once. A hidden page asks nothing. A question that fails makes
// the next one wait longer, and the person is not told.

import { getDefaultStore } from 'jotai';
import { cloudWorkflowRevision, getCloudWorkflow, getWorkflowPulse, rowToWorkflow, WebsiteApiError } from '../../api/website';
import { canvasGesture } from '../../components/canvas/hooks/canvasResizeWatch';
import { editingTitleAtom } from '../../components/canvas/InlineTitle';
import i18n from '../../i18n';
import '../../i18n/locales/en-surfaces/auditLog';
import { getMcpRuntime } from '../../mcp/runtime';
import { dialogIsOpen } from '../../state/dialogStack';
import { logError } from '../../state/logging';
import { toast } from '../../state/notifications';
import { runSubmittingAtom } from '../../state/runAtoms';
import { isBrowserDocumentHidden } from '../../utils/pollingPolicy';
import type { WorkflowAuditEntry } from '../auditLog/auditEntries';
import { auditOf } from '../auditLog/auditStores';
import { appName } from '../auditLog/auditText';
import { openModal } from '../modals/modalRegistry';
import type { CloudRows, CloudSaveQueue } from './cloudSaveQueue';
import { workflowDocuments } from './documents';
import type { OpenWorkflow } from './openWorkflow';
import { CHANGED_ELSEWHERE } from './undoNotice';

export const ASK_MS = 8_000;
export const QUIET_ASK_MS = 30_000;
export const QUIET_AFTER_MS = 10 * 60_000;
export const STOP_AFTER_MS = QUIET_AFTER_MS + 60 * 60_000;
/** How soon a newer workflow is tried again that came while the person was at work in the tab. */
const MOMENT_MS = 1_000;
const LONGEST_WAIT_MS = 5 * 60_000;
/** How long a row of a sample sheet stays in the workflow at most before it counts as what the workflow holds. */
const SHEET_ROW_MS = 30_000;
const NOTICE_MS = 60_000;

export interface Followed extends CloudRows {
  id: string;
  /** The tab as it is now. */
  tab: () => OpenWorkflow | undefined;
  /** Reads the team's runs and takes in those started elsewhere; false when they could not be told now. */
  readRuns: () => Promise<boolean>;
}

/** When the newest run was created that the editor has read, for each account and team. */
const readUpTo = new WeakMap<CloudSaveQueue, string | null>();

/** The person is in the middle of something that a newer workflow would take from under their hands. */
function handsOn(id: string, queue: CloudSaveQueue): boolean {
  const store = getDefaultStore();
  return store.get(runSubmittingAtom) || store.get(editingTitleAtom) !== null || dialogIsOpen() || canvasGesture()
    // A value that is being typed and that its step has not taken over (ParamControl), or a name for
    // the workflow (WorkflowTabs). A text that is no value and was left behind says so under its
    // field, and stays there.
    || (document.hasFocus() && Boolean(document.activeElement?.closest('[data-pending]'))) || queue.isSaving(id);
}

const CHANGES_IT = new Set<WorkflowAuditEntry['action']>(['create', 'update', 'version_restore']);

/** How long after a save its entry is written at most, to tell it from the entry of the next save. */
const ENTRY_MS = 1_000;

/**
 * The entries of the audit log for the changes between two revisions, newest
 * first; none while the log does not have the last of them yet. An entry is
 * written right after its save, by the same clock.
 */
async function entriesOf(id: string, held: string, revision: string): Promise<WorkflowAuditEntry[]> {
  try {
    const log = await auditOf(id).read?.({ assistant: false });
    const saves = (log?.entries ?? []).filter(({ action }) => CHANGES_IT.has(action));
    if (!saves.length || Date.parse(saves[0].at) < Date.parse(revision)) return [];
    return saves.filter(({ at }, index) => index === 0 || Date.parse(at) > Date.parse(held) + ENTRY_MS);
  } catch (error) {
    logError('workflow.follow.who', error);
    return [];
  }
}

function tell(entries: readonly WorkflowAuditEntry[]): void {
  const t = i18n.t;
  const byApp = ({ assistant, app }: WorkflowAuditEntry) => (assistant && app ? appName(app, t) : null);
  // What this person did in another window is no news beside what others did.
  const others = entries.filter(entry => !entry.mine || byApp(entry));
  const names = [...new Set(others.map(entry => byApp(entry) ?? entry.person).reverse())];
  const title = entries.length > 0 && others.length === 0 ? t('auditLog.changedByYou')
    : names.length === 0 || names.includes(null) ? t('auditLog.changedElsewhere')
      : names.length === 1 ? t('auditLog.changedBy', { name: names[0] })
        : t('auditLog.changedBySeveral', { names: new Intl.ListFormat(i18n.language).format(names as string[]) });
  toast.info(title, {
    id: CHANGED_ELSEWHERE, duration: NOTICE_MS,
    actions: [{ label: t('auditLog.showChanged'), onClick: () => openModal('audit'), dismiss: true }],
  });
}

/** Follows the workflow of the open tab until the returned function is called. */
export function followSaved({ id, queue, adopt, tab, readRuns }: Followed): () => void {
  const chat = getMcpRuntime() !== undefined;
  let stopped = false, asking = false, returned = false;
  /** The website said that the workflow is gone; `askedAgain`: a second time, or is about to be asked that. */
  let noRow = false, askedAgain = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  /** When somebody last touched the editor or something changed. */
  let touched = Date.now();
  let asked = 0, failures = 0, notBefore = 0;
  let saved: string | undefined;
  let sheetRow: { revision: string; until: number } | undefined;

  const hasRow = () => !noRow && queue.isServerBacked(id);
  /** In a live session with others the room has the truth. */
  const follows = () => hasRow() && queue.alive() && !workflowDocuments.isShared(id);
  /** The website has a newer state that the tab is to take or to meet. */
  const due = () => {
    const open = tab(), held = queue.revision(id);
    return Boolean(open && held && saved && follows() && Date.parse(saved) > Date.parse(held)
      && !(sheetRow?.revision === saved && Date.now() < sheetRow.until)
      // The person is told already, and chooses; also while they look at what was there before their change.
      && !workflowDocuments.isConflicted(id));
  };
  /** How long it is between two questions by now; undefined: nobody has been there for too long. */
  const pace = () => {
    const idle = Date.now() - touched;
    if (idle < QUIET_AFTER_MS) return ASK_MS;
    return chat || idle < STOP_AFTER_MS ? QUIET_ASK_MS : undefined;
  };

  const take = async () => {
    const runtime = getMcpRuntime();
    const held = queue.revision(id);
    // Not the host's get_workflow: it masks the secrets, and the tab would save the masks over them.
    const row = runtime ? rowToWorkflow(await runtime.readWorkflow(id)) : await getCloudWorkflow(id);
    const revision = cloudWorkflowRevision(row);
    if (!revision || row.id !== id) throw new Error('Invalid cloud workflow revision');
    saved = revision;
    /** The tab, unless something reached it, or somebody began to work in it, while an answer was on its way. */
    const still = () => (!stopped && queue.revision(id) === held && due() && !handsOn(id, queue) ? tab() : undefined);
    let open = still();
    if (!open) return;
    if (queue.isDirty(open)) {
      touched = Date.now();
      queue.meetNewerRow(open, row, revision);
      return;
    }
    if (queue.goesOnFrom(open, row, revision)) return;
    const entries = held ? await entriesOf(id, held, revision) : [];
    open = still();
    if (!open || queue.isDirty(open)) return;
    if (entries[0]?.notes.includes('sheet') && sheetRow?.revision !== revision) {
      // A sample sheet saves each of its rows for its run, and then what was there before: no edits to show.
      sheetRow = { revision, until: Date.now() + SHEET_ROW_MS };
      return;
    }
    touched = Date.now();
    adopt(row, revision, true);
    // In a chat the conversation says what it did.
    if (!chat) tell(entries);
  };

  /** `back`: the person has just come back to the window. */
  const ask = async (back: boolean) => {
    if (!follows()) {
      // Nothing of this tab to ask about: the runs alone, as often as somebody looks for them.
      if (chat || back) await readRuns();
      return;
    }
    let newestRun: string | null | undefined;
    if (back || !due() || Date.now() - asked >= (pace() ?? QUIET_ASK_MS)) {
      asked = Date.now();
      const pulse = await getWorkflowPulse(id);
      if (stopped) return;
      askedAgain = false;
      saved = pulse.updatedAt;
      newestRun = pulse.lastRunAt;
    }
    if (due() && !handsOn(id, queue)) await take();
    if (stopped || newestRun === undefined || newestRun === readUpTo.get(queue) || !await readRuns()) return;
    if (readUpTo.has(queue)) touched = Date.now();
    readUpTo.set(queue, newestRun);
  };

  const later = (wait: number) => {
    clearTimeout(timer);
    if (!stopped && !isBrowserDocumentHidden()) timer = setTimeout(run, Math.max(wait, notBefore - Date.now()));
  };
  const run = async () => {
    if (asking) return;
    asking = true;
    const back = returned;
    returned = false;
    try {
      await ask(back);
      failures = 0;
      notBefore = 0;
    } catch (error) {
      if (error instanceof WebsiteApiError && error.status === 404) {
        // The runs are looked for all the same.
        returned ||= back && !noRow;
        noRow = true;
      } else {
        if (failures === 0) logError('workflow.follow', error);
        failures += 1;
        notBefore = Date.now() + Math.min(ASK_MS * 2 ** failures, LONGEST_WAIT_MS);
      }
    } finally {
      asking = false;
      const wait = pace();
      if (returned && noRow) later(0);
      else if (wait && (chat || hasRow())) later(due() ? MOMENT_MS : wait);
    }
  };
  /** Somebody is there. A 404 can be wrong (a website that is being replaced): it is believed the second time. */
  const doubt = () => {
    if (!noRow || askedAgain) return false;
    noRow = false;
    askedAgain = true;
    return true;
  };

  const onReturn = () => {
    if (isBrowserDocumentHidden()) {
      clearTimeout(timer);
      return;
    }
    touched = Date.now();
    returned = true;
    doubt();
    later(0);
  };
  const onTouch = () => {
    const paused = Date.now() - touched >= QUIET_AFTER_MS;
    touched = Date.now();
    if (doubt() || paused) later(0);
  };
  const touches = ['pointerdown', 'keydown', 'wheel'] as const;
  document.addEventListener('visibilitychange', onReturn);
  window.addEventListener('focus', onReturn);
  for (const touch of touches) window.addEventListener(touch, onTouch, { capture: true, passive: true });
  if (chat || hasRow()) later(0);
  return () => {
    stopped = true;
    clearTimeout(timer);
    document.removeEventListener('visibilitychange', onReturn);
    window.removeEventListener('focus', onReturn);
    for (const touch of touches) window.removeEventListener(touch, onTouch, { capture: true });
    // Its way leads to the log of the workflow on screen.
    toast.dismiss(CHANGED_ELSEWHERE);
  };
}
