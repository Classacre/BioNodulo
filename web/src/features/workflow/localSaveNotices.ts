// What a local tab says, in words, once another window of the editor stored a
// newer version of its workflow. Loaded on first use by useLocalSaveNotices.
//
// A tab with changes of its own ('conflict') no longer has them stored: it
// gets one lasting warning with the two ways out the tab menu offers. Closed,
// the warning comes back with the next edit of that tab and when the tab is
// opened again (the rule of the cloud notices), and it goes once the tab is
// stored again or closed. A tab that only shows an older version ('stale')
// loses nothing: the tab on screen gets one short line, the others keep their
// ring and title until they are opened. Such a tab goes stale because the
// person works in the other window, so a line that falls due while this page
// is hidden is shown when the page is visible again.
import i18n from '../../i18n';
import { getNotificationsSnapshot, toast } from '../../state/notifications';
import { isUntitledWorkflowName } from '../../utils/workflowNaming';
import { workflowSaveKey, type OpenWorkflow } from './openWorkflow';
import type { TabSave } from './saveState';
import '../../i18n/locales/en-surfaces/workflowTabs';

export const LOCAL_SAVE_NOTICE_PREFIX = 'local-save-';
export const LOCAL_STALE_NOTICE_PREFIX = 'local-stale-';

/**
 * The editor as of its last effect: the local tabs' save states (none in a
 * cloud editor), the tabs, the one on screen, and the two ways out (the same
 * functions the tab menu's commands reach).
 */
export interface LocalNoticeInput {
  saves: ReadonlyMap<string, TabSave>;
  workflows: readonly OpenWorkflow[];
  activeId: string | undefined;
  loadLatest(id: string): unknown;
  saveAsCopy(id: string): unknown;
}

export interface LocalNoticeMemory {
  /** Per tab with a warning, the content and name it was last shown or seen for. */
  shown: Map<string, { key: string; name: string }>;
  lastActive?: string;
  /** The tabs that were stale at the last call. */
  stale: Set<string>;
  /** The tab whose short line was shown last. */
  staleFor?: string;
  /** The tab on screen whose line fell due while the page was hidden. */
  owed?: string;
}

/** What one editor shares with its notices: its trigger writes the input, the notices keep their memory. */
export interface LocalNoticeBox {
  input?: LocalNoticeInput;
  /** The editor has asked for the notices. */
  started?: boolean;
  memory?: LocalNoticeMemory;
}

// The editor synced last: the one on screen. An editor that went away (a
// test, a second mount) is not woken by the page becoming visible again.
let latest: LocalNoticeBox | undefined;
let listening = false;

function onVisibility() {
  if (latest && document.visibilityState === 'visible') syncLocalSaveNotices(latest, true);
}

const t = i18n.t.bind(i18n);

function nameOf(wf: OpenWorkflow): string {
  return !wf.name || isUntitledWorkflowName(wf.name) ? t('common.untitled') : wf.name;
}

/**
 * Brings the notices in line with the editor's input in `box`. `shown`: the
 * page has just become visible, which counts as opening the tab on screen for
 * its short line.
 */
export function syncLocalSaveNotices(box: LocalNoticeBox, shown = false): void {
  const input = box.input;
  if (!input) return;
  latest = box;
  if (!listening) {
    listening = true;
    document.addEventListener('visibilitychange', onVisibility);
  }
  const memory: LocalNoticeMemory = box.memory ??= { shown: new Map(), stale: new Set() };
  const { saves, workflows, activeId } = input;
  const open = new Map(workflows.map(wf => [wf.id, wf]));
  const opened = activeId !== memory.lastActive ? activeId : undefined;
  const isIn = (id: string, state: TabSave['state']) => {
    const save = saves.get(id);
    return save?.state === state && save.where === 'local' && open.has(id);
  };
  const loadLatest = (id: string) => ({
    label: t('workflowTabs.loadOtherWindow'), dismiss: true, onClick: () => { void box.input?.loadLatest(id); },
  });

  for (const id of [...memory.shown.keys()]) {
    if (isIn(id, 'conflict')) continue;
    toast.dismiss(LOCAL_SAVE_NOTICE_PREFIX + id);
    memory.shown.delete(id);
  }
  const visible = new Set(getNotificationsSnapshot().map(notification => notification.id));
  for (const [id, wf] of open) {
    if (!isIn(id, 'conflict')) continue;
    const noticeId = LOCAL_SAVE_NOTICE_PREFIX + id;
    const want = { key: workflowSaveKey(wf), name: nameOf(wf) };
    const title = t('workflowTabs.notice.conflictTitle', { name: want.name });
    const last = memory.shown.get(id);
    if (last) {
      if (visible.has(noticeId)) {
        // In place: a message pushed again would count as news and open the peek again.
        if (last.name !== want.name) toast.update(noticeId, { title });
        memory.shown.set(id, want);
        continue;
      }
      // Closed by the person: owed again for an edit made since, or when the tab comes back on screen.
      if (last.key === want.key && opened !== id) continue;
    }
    memory.shown.set(id, want);
    // Both ways out end the conflict at once, so the warning goes with the press:
    // a second press would ask the other window for a version already taken.
    toast.show({
      id: noticeId, tone: 'warning', duration: 0, dismissible: true,
      title,
      message: t('workflowTabs.notice.conflictMessage'),
      actions: [loadLatest(id), {
        label: t('workflowTabs.keepMineAsCopy'), dismiss: true, onClick: () => { void box.input?.saveAsCopy(id); },
      }],
    });
  }

  const stale = new Set([...open.keys()].filter(id => isIn(id, 'stale')));
  if (memory.staleFor && !stale.has(memory.staleFor)) {
    toast.dismiss(LOCAL_STALE_NOTICE_PREFIX + memory.staleFor);
    memory.staleFor = undefined;
  }
  if (memory.owed !== activeId || !stale.has(memory.owed ?? '')) memory.owed = undefined;
  const due = activeId !== undefined && stale.has(activeId)
    && (shown || opened === activeId || !memory.stale.has(activeId) || memory.owed === activeId);
  if (due && document.visibilityState === 'hidden') memory.owed = activeId;
  else if (due) {
    if (memory.staleFor && memory.staleFor !== activeId) toast.dismiss(LOCAL_STALE_NOTICE_PREFIX + memory.staleFor);
    memory.staleFor = activeId;
    memory.owed = undefined;
    toast.show({
      id: LOCAL_STALE_NOTICE_PREFIX + activeId, tone: 'info', dismissible: true,
      title: t('workflowTabs.notice.staleTitle', { name: nameOf(open.get(activeId)!) }),
      message: t('workflowTabs.notice.staleMessage'),
      actions: [loadLatest(activeId)],
    });
  }
  memory.stale = stale;
  memory.lastActive = activeId;
}
