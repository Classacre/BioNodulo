// Every modal the editor opens by name. A modal's code is loaded the first
// time it opens, it is mounted only while open (by ModalHost), and opening one
// exclusive modal replaces the one that was open. The AI drawer is the one
// surface here that stays open next to the others.
//
// Open state lives in the default jotai store, so a command, a menu item or a
// panel opens a modal with one call and needs nothing from the shell.

import { lazy } from 'react';
import { atom, getDefaultStore, useAtomValue } from 'jotai';
import type { NodeMetadata } from '../../types';

export const MODALS = {
  export: { exclusive: true, component: lazy(() => import('../../components/modals/ExportModal')) },
  import: { exclusive: true, component: lazy(() => import('../../components/modals/ImportModal')) },
  outputDiff: { exclusive: true, component: lazy(() => import('../../components/modals/OutputDiffModal')) },
  bulkParams: { exclusive: true, component: lazy(() => import('../../components/modals/BulkParamModal')) },
  doctor: { exclusive: true, component: lazy(() => import('../../components/modals/WorkflowDoctorModal')) },
  batchSheet: { exclusive: true, component: lazy(() => import('../../components/modals/BatchSampleSheetModal')) },
  gettingStarted: { exclusive: true, component: lazy(() => import('../../components/modals/GettingStartedModal')) },
  shortcuts: { exclusive: true, component: lazy(() => import('../../components/ui/KeyboardShortcutsModal')) },
  openWorkflow: { exclusive: true, component: lazy(() => import('../../components/modals/OpenWorkflowModal')) },
  toolAtlas: { exclusive: true, component: lazy(() => import('../../components/modals/ToolAtlas')) },
  ai: { exclusive: false, component: lazy(() => import('../../components/modals/AIWorkflowModal')) },
} as const;

export type ModalId = keyof typeof MODALS;

/** What a modal is opened with. The others take nothing: they show the open workflow. */
export interface ModalArgs {
  /** The nodes to edit together: the selection when the dialog opened. */
  bulkParams: { nodeIds: readonly string[] };
  /** How the Atlas adds a node; it shows the shell's catalogue. */
  toolAtlas: { onAddNode: (meta: NodeMetadata) => void };
}

type ArgsOf<Id extends ModalId> = Id extends keyof ModalArgs ? ModalArgs[Id] : undefined;

export interface OpenModal<Id extends ModalId = ModalId> {
  id: Id;
  args: ArgsOf<Id>;
}

const store = getDefaultStore();

/** The exclusive modal that is open, if any. */
export const activeModalAtom = atom<OpenModal | null>(null);
/** Surfaces that stay open beside the exclusive modal (the AI drawer). */
const openDrawersAtom = atom<ReadonlySet<ModalId>>(new Set<ModalId>());

/** Opens a modal; the ones listed in ModalArgs take their arguments here. */
export function openModal<Id extends ModalId>(id: Id, ...args: Id extends keyof ModalArgs ? [ModalArgs[Id]] : []): void {
  if (MODALS[id].exclusive) {
    store.set(activeModalAtom, { id, args: args[0] } as OpenModal);
    return;
  }
  const open = store.get(openDrawersAtom);
  if (!open.has(id)) store.set(openDrawersAtom, new Set([...open, id]));
}

export function closeModal(id: ModalId): void {
  if (MODALS[id].exclusive) {
    if (store.get(activeModalAtom)?.id === id) store.set(activeModalAtom, null);
    return;
  }
  const open = store.get(openDrawersAtom);
  if (!open.has(id)) return;
  const next = new Set(open);
  next.delete(id);
  store.set(openDrawersAtom, next);
}

export function isModalOpen(id: ModalId): boolean {
  return MODALS[id].exclusive ? store.get(activeModalAtom)?.id === id : store.get(openDrawersAtom).has(id);
}

/**
 * Open or close a modal that takes no arguments, like a boolean setter: for
 * the layout code that folds drawers, which works with setState-style values.
 */
export function setModalOpen(id: Exclude<ModalId, keyof ModalArgs>, open: boolean | ((wasOpen: boolean) => boolean)): void {
  const next = typeof open === 'function' ? open(isModalOpen(id)) : open;
  if (next) openModal(id);
  else closeModal(id);
}

export function useActiveModal(): OpenModal | null {
  return useAtomValue(activeModalAtom, { store });
}

export function useModalOpen(id: ModalId): boolean {
  const active = useAtomValue(activeModalAtom, { store });
  const drawers = useAtomValue(openDrawersAtom, { store });
  return MODALS[id].exclusive ? active?.id === id : drawers.has(id);
}
