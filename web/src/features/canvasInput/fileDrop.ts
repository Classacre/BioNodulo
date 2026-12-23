// Files dragged from the desktop: the frame that says the canvas takes them,
// and what becomes of a drop. A PNG or JSON file with a workflow opens as an
// import does; a format of another program goes to the Import dialog, which
// converts it; every other file is named in one message that says why it did
// not open. Loaded when the first file comes over the window (fileDropGuard.ts).
import { getDefaultStore, type Atom } from 'jotai';
import { getCommandContext } from '../../commands/context';
import { templateReplaceScope } from '../../components/panels/templateReplace';
import i18n from '../../i18n';
import '../../i18n/locales/en-surfaces/fileDrop';
import '../../i18n/locales/en-surfaces/importModal';
import { collabRoom, collabRoomIdAtom } from '../../state/collabSession';
import { confirmDialog } from '../../state/dialogs';
import { logError } from '../../state/logging';
import { toast } from '../../state/notifications';
import { openWorkflowAtom, openWorkflowIdAtom } from '../../state/openTab';
import type { Workflow } from '../../types';
import { openModal } from '../modals/modalRegistry';
import {
  asWorkflow, importFormatOf, isPngFile, readText, workflowInPng, type ImportDraft,
} from '../workflow/readWorkflowFile';

/** Each file takes a tab and is brought on screen. */
const MAX_FILES = 10;
/** JSON is parsed while the page waits: a file of this size takes a fifth of a second. */
const MAX_MEGABYTES = 20;

/** A drag that sends no event any more is over; while one rests, the browser goes on repeating dragover. */
const SILENT_MS = 1000;
/** After the drag left the window. Some browsers say so at every inner edge too, and dragover follows. */
const LEFT_MS = 100;
/** How long a workflow may take to come on screen before the next file is opened regardless. */
const SHOWN_WITHIN_MS = 1000;

const store = getDefaultStore();

let framed: HTMLElement | null = null;
let ending = 0;

function endDragIn(ms: number): void {
  window.clearTimeout(ending);
  ending = window.setTimeout(() => showDrag(false, null), ms);
}

/** Draws the frame on `canvas` alone, and keeps the page's iframes from taking the drag while there is one (canvas.css). */
function showDrag(dragging: boolean, canvas: HTMLElement | null): void {
  document.documentElement.toggleAttribute('data-file-drag', dragging);
  if (framed !== canvas) {
    framed?.removeAttribute('data-file-drop');
    canvas?.setAttribute('data-file-drop', i18n.t('fileDrop.hint'));
    framed = canvas;
  }
  window.clearTimeout(ending);
  if (dragging) endDragIn(SILENT_MS);
}

// A drag that leaves the window or is cancelled is over without a drop.
window.addEventListener('dragleave', event => {
  if (!event.relatedTarget && document.documentElement.hasAttribute('data-file-drag')) endDragIn(LEFT_MS);
});

let drops: Promise<void> = Promise.resolve();

/** A file drag over the page: on `canvas`, or beside it (null). `files` are what was dropped, null while it moves. */
export function onFileDrag(canvas: HTMLElement | null, files: File[] | null): void {
  if (!files) {
    showDrag(true, canvas);
    return;
  }
  showDrag(false, null);
  if (!canvas) return;
  // One drop at a time: two would ask about the same shared workflow.
  drops = drops.then(() => openDroppedFiles(files)).catch(error => logError('fileDrop.drop', error));
}

type ReadFile = { workflow: Workflow } | { draft: ImportDraft } | { refused: string };

/** The key of the sentence for a file that is no workflow file: where data files go. */
function notAWorkflowFile(): string {
  const context = getCommandContext();
  // A guest's files are not the host's to keep.
  if (context?.hostGuest) return 'fileDrop.reason.other';
  return context?.editorMode ? 'fileDrop.reason.otherCloud' : 'fileDrop.reason.otherLocal';
}

/** What a dropped file holds; `alone` when it is the only one of its drop. */
async function readDroppedFile(file: File, alone: boolean): Promise<ReadFile> {
  const png = isPngFile(file);
  const format = png ? null : importFormatOf(file.name);
  if (!png && !format) return { refused: notAWorkflowFile() };
  if (format && format !== 'json' && !alone) return { refused: 'fileDrop.reason.converted' };
  if (file.size > MAX_MEGABYTES * 1024 * 1024) return { refused: 'fileDrop.reason.tooLarge' };
  try {
    if (png) return accepted(await workflowInPng(file), 'importModal.errors.noPngWorkflowMessage');
    const source = await readText(file);
    if (format && format !== 'json') return { draft: { format, source } };
    let value: unknown;
    try { value = JSON.parse(source); } catch { return { refused: 'fileDrop.reason.broken' }; }
    return accepted(asWorkflow(value), 'fileDrop.reason.noWorkflow');
  } catch (error) {
    logError('fileDrop.read', error);
    return { refused: 'fileDrop.reason.unreadable' };
  }
}

function accepted(workflow: Workflow | null, refused: string): ReadFile {
  // A name that is no text breaks the tab strip, and in a shared session everyone's.
  return workflow && typeof (workflow.name ?? '') === 'string' ? { workflow } : { refused };
}

/**
 * The open workflow when everyone in a shared session has it: a drop replaces
 * it. Not for somebody who may only view the session: what they drop opens in
 * tabs of its own, as everywhere outside a session.
 */
function sharedWorkflow(): Workflow | null {
  if (collabRoom.current?.viewerOfSession()) return null;
  const open = store.get(openWorkflowAtom);
  return open && store.get(collabRoomIdAtom) === open.id ? open : null;
}

/** Whether the open shared workflow takes a drop of `count` files; says why when it does not. */
function sessionTakes(count: number): boolean {
  if (count === 1 || !sharedWorkflow()) return true;
  toast.warning(i18n.t('fileDrop.oneInSession'));
  return false;
}

/** Whether a shared workflow with nodes may be replaced: nothing to ask elsewhere. */
async function mayReplace(name: string): Promise<boolean> {
  const shared = sharedWorkflow();
  if (!shared || !templateReplaceScope({ collabSession: true, hostedEditor: false, nodeCount: shared.nodes.length })) return true;
  const agreed = await confirmDialog({
    title: i18n.t('templates.replaceTitle'),
    message: i18n.t('templates.replaceSessionMessage', { template: name, workflow: shared.name || i18n.t('common.untitled') }),
    confirmLabel: i18n.t('templates.replaceConfirm'),
    tone: 'danger',
  });
  if (!agreed) return false;
  // The answer is about that workflow. Somebody who was made a viewer meanwhile
  // replaces nothing: the file opens beside it.
  const now = sharedWorkflow();
  return !now || now.id === shared.id;
}

function changed(watched: Atom<unknown>, from: unknown): Promise<void> {
  return new Promise(resolve => {
    const done = () => {
      unsubscribe();
      window.clearTimeout(late);
      resolve();
    };
    const unsubscribe = store.sub(watched, done);
    const late = window.setTimeout(done, SHOWN_WITHIN_MS);
    if (store.get(watched) !== from) done();
  });
}

/**
 * Opens a workflow as an import does; null when it did not open. The promise
 * resolves once it is on screen: only then do the tab names, and the content
 * of a shared workflow, hold it, which the next file is judged by.
 */
function open(workflow: Workflow, importWorkflow: (workflow: Workflow) => boolean): Promise<void> | null {
  const watched: Atom<unknown> = sharedWorkflow() ? openWorkflowAtom : openWorkflowIdAtom;
  const before = store.get(watched);
  return importWorkflow(workflow) ? changed(watched, before) : null;
}

async function openDroppedFiles(files: readonly File[]): Promise<void> {
  if (!sessionTakes(files.length)) return;
  if (files.length > MAX_FILES) {
    toast.warning(i18n.t('fileDrop.tooMany', { limit: MAX_FILES }));
    return;
  }
  const sentence = (key: string) => i18n.t(key, { limit: MAX_MEGABYTES });
  if (files.length === 0) {
    // The program the drag came from offers a file the browser cannot take.
    toast.warning(i18n.t('fileDrop.notOpened', { count: 1 }), { message: sentence('fileDrop.reason.unreadable') });
    return;
  }

  const opened: string[] = [];
  const refused = new Map<string, string[]>();
  const refuse = (reason: string, file: File) => refused.set(reason, [...(refused.get(reason) ?? []), file.name]);
  let onScreen: Promise<void> | null = null;
  for (const file of files) {
    await onScreen;
    const read = await readDroppedFile(file, files.length === 1);
    if ('refused' in read) {
      refuse(read.refused, file);
      continue;
    }
    if ('draft' in read) {
      openModal('import', read.draft);
      return;
    }
    const name = read.workflow.name || file.name;
    // The open tab can be another one than at the drop: the session is asked about again.
    if (!sessionTakes(files.length) || !await mayReplace(name)) return;
    const services = getCommandContext()?.services;
    if (!services) return;
    try {
      onScreen = open(read.workflow, services.importWorkflow);
      if (onScreen) opened.push(name);
      else refuse('fileDrop.reason.accountChanged', file);
    } catch (error) {
      logError('fileDrop.open', error);
      refuse('fileDrop.reason.noWorkflow', file);
    }
  }

  // One message: the tabs show what opened, the message names what did not. It
  // does not wait for the last file to be on screen, so that what the import
  // has to say about that one comes after it and is the message shown.
  const count = [...refused.values()].flat().length;
  if (count > 0) {
    toast.warning(i18n.t('fileDrop.notOpened', { count }), {
      // Shown as running text: the quotes tell where the next reason begins.
      message: [...refused].map(([reason, names]) => `${names.map(name => `"${name}"`).join(', ')}: ${sentence(reason)}`).join(' '),
    });
  } else {
    toast.success(i18n.t('fileDrop.opened', { count: opened.length }), { message: opened.join(', ') });
  }
  await onScreen;
}
