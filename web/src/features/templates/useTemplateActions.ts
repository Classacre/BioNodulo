// Putting a whole workflow into a tab: a template (from the gallery, a
// ?template= link or the recent list), an import (the import dialog, a file
// dropped on the canvas or from the Files panel, a #share link) and what the
// assistant applies. Each opens fitted on the canvas; content that replaces a
// tab's own is one undo step and goes to the tab's room as a whole. Only what
// the assistant applies is worked into what is there by now, in a room and in a
// tab that changed since the assistant was asked (applyInRoom.ts). Who may only
// view a session gets everything they open in a tab of its own: the shared one
// is not theirs to replace.
import { useCallback, useEffect, useRef } from 'react';
import type { TFunction } from 'i18next';
import { getDefaultStore } from 'jotai';
import { apiGet } from '../../api/client';
import type { WorkflowCanvasRef } from '../../components/canvas/canvasModel';
import type { RoomContent } from '../../collab/yjsDoc';
import { templateLinkFillsOpenTab, useConfirmTemplateReplace } from '../../components/panels/templateReplace';
import { queueContentOpened } from '../../hooks/workflow/useQueueMode';
import { getLocalTemplateWorkflow } from '../../localTemplates';
import { collabRoom, collabRoomIdAtom } from '../../state/collabSession';
import { logError } from '../../state/logging';
import { toast } from '../../state/notifications';
import { rememberRecentWorkflow, type RecentWorkflow } from '../../state/recentWorkflows';
import { logTelemetry } from '../../state/telemetry';
import type { ObjectInfo, TemplateInfo, Workflow } from '../../types';
import type { BrowserStorageScope } from '../../utils/browserStorageScope';
import { withReadableLinks } from '../../utils/workflowEdges';
import { withWorkflowId } from '../../utils/workflowId';
import { clearShareHash, readWorkflowFromHash } from '../../utils/workflowShare';
import { notifyCodeLoadFailure } from '../../utils/codeLoadNotice';
import { renderRecentThumbnail } from '../../utils/workflowThumbnail';
import { saveMarks } from '../auditLog/saveMarks';
import { foreignContent, noteForeignContent } from '../runs/foreignContent';
import { workflowDocuments } from '../workflow/documents';
import { noteDroppedLinks, type OpenWorkflow } from '../workflow/openWorkflow';
import { placeNodes } from '../workflow/placeNodes';
import { remapTemplateWorkflow } from './templateIds';
import { useTemplateDeepLink } from './templateDeepLink';

async function fetchTemplateWorkflow(template: TemplateInfo): Promise<Workflow | null> {
  try {
    const data = await apiGet<Workflow>(`/api/workflow_templates/${template.filename}`);
    return data ? remapTemplateWorkflow(data) : null;
  } catch {
    const data = await getLocalTemplateWorkflow(template.filename).catch(error => {
      logError('templates.local', error);
      return null;
    });
    return data ? remapTemplateWorkflow(data) : null;
  }
}

/**
 * Whether this person may only view the session they are in, whichever tab is
 * on screen. A room that is not there yet counts as writable.
 */
const viewsSession = () => Boolean(collabRoom.current?.viewerOfSession());

/** The name of the workflow on screen when it is a shared one this person may only view, else null. */
const viewedOnly = (open: OpenWorkflow, t: TFunction) => (
  collabRoom.current?.canWrite() === false ? open.name || t('common.untitled') : null
);

/**
 * Says what the person could not know about what just opened: how many nodes
 * were given a place, beside which shared workflow it opened, and which
 * passwords an export left out of it (`brought`: they read *** there).
 */
function noteOpened(placed: number, beside: string | null, brought: Workflow | null = null, objectInfo: ObjectInfo = {}): void {
  const masked = brought && JSON.stringify(brought).includes('***') ? brought : null;
  if (placed === 0 && beside === null && !masked) return;
  import('./openedNotices').then(unit => unit.showOpenedNotices(placed, beside, masked, objectInfo), notifyCodeLoadFailure);
}

/** Whether the tab still holds what a proposal was made from. Where a no is wrong, working the proposal in gives the same. */
function stillHolds(tab: OpenWorkflow | undefined, madeFrom: RoomContent): boolean {
  const text = ({ nodes, edges, parameters, comments }: RoomContent, name: string) => (
    JSON.stringify([name, nodes.map(({ node_info: _info, ...node }) => node), edges, parameters, comments]));
  return tab !== undefined && text(tab, tab.name || madeFrom.name) === text(madeFrom, madeFrom.name);
}

export interface TemplateActionsHost {
  editorMode: boolean;
  /** A ?template= link opens once this is true: settings, configuration and, hosted, the restored cloud tabs. */
  linkReady: boolean;
  /** Colours the thumbnails of the recent list by category. */
  objectInfo: ObjectInfo;
  /** The open tabs, the open one and the unsaved ones, as they are now. */
  workflowsRef: { current: readonly OpenWorkflow[] };
  activeWorkflowRef: { current: OpenWorkflow };
  dirtyIdsRef: { current: ReadonlySet<string> };
  activeIndex: number;
  activeWorkflowId: string;
  /** The open tab is in a collaboration room. */
  collabSessionActive: boolean;
  /** The browser storage the recent list is kept in, and the owner it belongs to (see useOwnershipEpoch). */
  storageScope: BrowserStorageScope;
  storageOwner: object;
  storageOwnerRef: { current: object };
  setWorkflow: (index: number, updater: (workflow: Workflow) => Workflow) => void;
  addWorkflow: (workflow: Workflow, options?: { distinctName?: boolean }) => string;
  setActiveIndex: (index: number) => void;
  canvasRef: { current: Pick<WorkflowCanvasRef, 'frameWorkflow'> | null };
  t: TFunction;
}

export interface TemplateActions {
  /** Resolves false when the person keeps the open workflow, so the gallery stays open. */
  loadTemplate: (template: TemplateInfo, source?: 'gallery' | 'link') => Promise<boolean>;
  /** Opens a workflow the person brought. False when it was not: the page just went to another account. */
  importWorkflow: (workflow: Workflow) => boolean;
  /**
   * Applies the assistant's proposal; `madeFrom` is what it was made from,
   * when that is known. Resolves false when the person was asked and it was
   * not applied, or it could not be.
   */
  applyWorkflow: (workflow: Workflow, madeFrom?: RoomContent) => Promise<boolean>;
  /** An entry of the recent list: a template is loaded again, an open workflow is shown. */
  openRecent: (entry: RecentWorkflow) => Promise<void>;
}

export function useTemplateActions({
  editorMode, linkReady, objectInfo, workflowsRef, activeWorkflowRef, dirtyIdsRef, activeIndex, activeWorkflowId,
  collabSessionActive, storageScope, storageOwner, storageOwnerRef, setWorkflow, addWorkflow, setActiveIndex, canvasRef, t,
}: TemplateActionsHost): TemplateActions {
  // A tab's content replaced as a whole: what it held is one Undo away (also
  // on a tab with no edit yet), and in a room it goes out like any edit.
  const replaceDocument = useCallback((index: number, id: string, received: Workflow) => {
    const { workflow: shared, dropped } = withReadableLinks(received);
    workflowDocuments.contentReplaced(id);
    setWorkflow(index, () => shared);
    if (collabSessionActive) collabRoom.current?.replaceWorkflow(shared);
    noteDroppedLinks(id, shared.name, dropped);
  }, [collabSessionActive, setWorkflow]);

  const confirmTemplateReplace = useConfirmTemplateReplace({
    collabSession: collabSessionActive,
    hostedEditor: editorMode,
    workflowRef: activeWorkflowRef,
  });
  // From the gallery, a template replaces the open workflow in a shared session
  // and in the hosted editor (after asking), and opens a new tab elsewhere. A
  // link is followed without the person having chosen the open tab: it fills
  // that tab only when the tab is blank and untouched, and otherwise opens a
  // new tab (in the hosted editor a new cloud workflow), so it never overwrites
  // anything and needs no question. A blank tab whose room someone else is in
  // is not filled either. Who may only view the session is asked nothing and
  // gets a new tab.
  const loadTemplate = useCallback(async (template: TemplateInfo, source: 'gallery' | 'link' = 'gallery'): Promise<boolean> => {
    const viewer = viewsSession();
    const intoOpenTab = !viewer && (source === 'link'
      ? templateLinkFillsOpenTab(
        activeWorkflowRef.current,
        dirtyIdsRef.current.has(activeWorkflowRef.current.id),
        collabSessionActive && Boolean(collabRoom.current?.othersPresent()),
      )
      : collabSessionActive || editorMode);
    if (source === 'gallery' && !viewer && !await confirmTemplateReplace(template)) return false;
    logTelemetry('template.load', { id: template.id, name: template.name, category: template.category });
    const wf = await fetchTemplateWorkflow(template);
    // The page went to another account meanwhile. A link is then followed there; what was picked in the gallery is not.
    if (storageOwnerRef.current !== storageOwner) return source !== 'link';
    if (!wf) return true;
    // A link is followed once the template has arrived: the blank tab it was
    // to fill may have been typed into, or left, meanwhile, and then the
    // template opens in a tab of its own instead. So it does for somebody who
    // was made a viewer meanwhile; a viewer who no longer is one was not asked.
    const targetId = activeWorkflowId;
    const fillsTab = intoOpenTab && !viewsSession() && (source !== 'link' || (activeWorkflowRef.current.id === targetId && templateLinkFillsOpenTab(
      activeWorkflowRef.current,
      dirtyIdsRef.current.has(targetId),
      collabSessionActive && Boolean(collabRoom.current?.othersPresent()),
    )));
    let openedId = targetId;
    const beside = viewedOnly(activeWorkflowRef.current, t);
    const targetIndex = workflowsRef.current.findIndex(open => open.id === targetId);
    if (fillsTab && targetIndex >= 0) {
      // Keep the SAME workflow id and replace its content. Collab needs this so
      // a shared room stays on one id; the cloud editor needs it so the template
      // persists to the workflow row the tab already has. A template without
      // parameters must not inherit runtime parameters from the workflow that
      // was open before it.
      // Opening a template is no edit: a queue mode runs it after the person's own edits only.
      queueContentOpened(targetId);
      replaceDocument(targetIndex, targetId, withWorkflowId(wf, targetId));
    } else {
      openedId = addWorkflow(wf);
    }
    rememberRecentWorkflow({
      id: openedId,
      name: wf.name || template.name || t('common.untitled'),
      source: 'template',
      filename: template.filename,
      thumbnailUrl: (template as { thumbnail_url?: string }).thumbnail_url || renderRecentThumbnail(wf, objectInfo),
      nodeCount: wf.nodes?.length ?? 0,
    }, storageScope);
    // Whole, in the part of the canvas no panel or overlay covers.
    canvasRef.current?.frameWorkflow(openedId);
    noteOpened(0, beside);
    return true;
  }, [
    activeWorkflowId, addWorkflow, collabSessionActive, confirmTemplateReplace, editorMode, replaceDocument, t, storageScope,
    storageOwner, storageOwnerRef, activeWorkflowRef, dirtyIdsRef, workflowsRef, objectInfo, canvasRef,
  ]);

  // ?template=<id> opens that template the way the gallery would, once the
  // open tabs are restored.
  const loadTemplateLink = useCallback((template: TemplateInfo) => loadTemplate(template, 'link'), [loadTemplate]);
  useTemplateDeepLink(linkReady, loadTemplateLink);

  const openRecent = useCallback(async (entry: RecentWorkflow) => {
    if (storageOwnerRef.current !== storageOwner) return;
    if (entry.filename) {
      const template = {
        id: entry.id, name: entry.name, filename: entry.filename, category: '', tags: [], tools: [], description: '',
        node_count: entry.nodeCount ?? 0,
      } as TemplateInfo;
      await loadTemplate(template);
      return;
    }
    // A workflow opened before is shown when its tab is open. Asking for it as
    // the room to wait for would close the session's room until a tab of that
    // id came on screen.
    const index = workflowsRef.current.findIndex(open => open.id === entry.id);
    if (index >= 0) setActiveIndex(index);
  }, [loadTemplate, setActiveIndex, storageOwner, storageOwnerRef, workflowsRef]);

  const importWorkflow = useCallback((received: Workflow): boolean => {
    if (storageOwnerRef.current !== storageOwner) return false;
    // Here and not only in the tab: the catalogue tells how tall a node is, and
    // the room and the picture get the same places.
    const { workflow: wf, placed } = placeNodes(received, objectInfo);
    logTelemetry('workflow.import', { name: wf.name, nodes: wf.nodes?.length ?? 0 });
    // A collaboration session replaces the shared tab's content; otherwise the
    // import opens in a tab of its own, with an id addWorkflow keeps distinct.
    let openedId = activeWorkflowId;
    const beside = viewedOnly(activeWorkflowRef.current, t);
    if (collabSessionActive && !viewsSession()) replaceDocument(activeIndex, activeWorkflowId, withWorkflowId(wf, activeWorkflowId));
    else openedId = addWorkflow(wf, { distinctName: true });
    // Somebody else may have made it: a queue mode does not run it before the
    // person presses Run. Before anything that could fail and leave it unmarked.
    if (wf.nodes?.length) foreignContent.mark(openedId);
    rememberRecentWorkflow({
      id: openedId,
      name: wf.name || t('workflowImport.importedFallbackName'),
      source: 'import',
      thumbnailUrl: renderRecentThumbnail(wf, objectInfo),
      nodeCount: wf.nodes?.length ?? 0,
    }, storageScope);
    canvasRef.current?.frameWorkflow(openedId);
    noteOpened(placed, beside, wf, objectInfo);
    return true;
  }, [
    activeIndex, activeWorkflowId, addWorkflow, collabSessionActive, replaceDocument, t, storageScope, storageOwner, storageOwnerRef,
    objectInfo, canvasRef, activeWorkflowRef,
  ]);

  // A #share link's workflow is taken out of the address at start, so a
  // reload does not import it again, also when the import fails midway.
  const pendingShareRef = useRef<Workflow | null>(null);
  useEffect(() => {
    const wf = readWorkflowFromHash();
    if (!wf) return;
    pendingShareRef.current = wf;
    clearShareHash();
  }, []);
  useEffect(() => {
    const pending = pendingShareRef.current;
    if (!pending) return;
    pendingShareRef.current = null;
    importWorkflow(pending);
    toast.success(t('workflowImport.loadedFromUrl'), { message: pending.name || t('workflowImport.untitledLower') });
  }, [importWorkflow, t]);

  const applyWorkflow = useCallback(async (wf: Workflow, madeFrom?: RoomContent): Promise<boolean> => {
    const { workflow: readable, dropped } = withReadableLinks(wf);
    const shared = withWorkflowId(readable, activeWorkflowId);
    const placeOf = () => workflowsRef.current.findIndex(open => open.id === activeWorkflowId);
    const heldTab = (): OpenWorkflow | undefined => workflowsRef.current[placeOf()];
    // A proposal that brings no parameters or comments leaves the tab's alone.
    const whole = (held = heldTab()) => (
      { ...shared, parameters: shared.parameters ?? held?.parameters, comments: shared.comments ?? held?.comments }
    );
    const appliedTo = (id: string) => {
      noteDroppedLinks(id, shared.name, dropped);
      return true;
    };
    const replace = () => {
      const next = whole();
      // The assistant made it: a queue mode does not run it before the person presses Run.
      noteForeignContent(heldTab(), next);
      workflowDocuments.setApart(activeWorkflowId);
      saveMarks.note(activeWorkflowId, 'assistant');
      replaceDocument(placeOf(), activeWorkflowId, next);
    };
    const openBeside = () => {
      const beside = viewedOnly(activeWorkflowRef.current, t);
      const openedId = addWorkflow(whole(), { distinctName: true });
      saveMarks.note(openedId, 'assistant');
      foreignContent.mark(openedId);
      canvasRef.current?.frameWorkflow(openedId);
      noteOpened(0, beside);
      return appliedTo(openedId);
    };
    // Somebody else may have changed the tab since (followSaved.ts), or the person did.
    if (!collabSessionActive && (!madeFrom || stillHolds(heldTab(), madeFrom))) {
      replace();
      return appliedTo(activeWorkflowId);
    }
    /** Who may only view the session may not write into its room; a tab outside it is their own. */
    const viewsIt = () => collabSessionActive && viewsSession();
    if (viewsIt()) return openBeside();
    const unit = await import('./applyInRoom').catch((error: unknown) => {
      logError('assistant.apply', error);
      toast.error(t('errorBoundary.loadFailedTitle'), { message: t('errorBoundary.loadFailedHint') });
    });
    if (!unit) return false;
    // Somebody made a viewer meanwhile may not write into the room any more.
    const asBefore = () => activeWorkflowRef.current.id === activeWorkflowId
      && (getDefaultStore().get(collabRoomIdAtom) === activeWorkflowId) === collabSessionActive && !viewsIt();
    const applied = await unit.applyInRoom({
      current: () => (asBefore() ? workflowsRef.current[placeOf()] ?? null : null),
      update: updater => setWorkflow(placeOf(), updater),
      replace,
    }, shared, madeFrom);
    if (applied) return appliedTo(activeWorkflowId);
    return activeWorkflowRef.current.id === activeWorkflowId && viewsIt() ? openBeside() : false;
  }, [activeWorkflowId, activeWorkflowRef, addWorkflow, canvasRef, collabSessionActive, replaceDocument, setWorkflow, t, workflowsRef]);

  return { loadTemplate, importWorkflow, applyWorkflow, openRecent };
}
