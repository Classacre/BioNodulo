// Every modal the editor opens by name. A modal's code is loaded the first
// time it opens, it is mounted only while open (by ModalHost), and opening one
// replaces the one that was open.
//
// Open state lives in the default jotai store, so a command, a menu item or a
// panel opens a modal with one call and needs nothing from the shell.

import { lazy } from 'react';
import { atom, getDefaultStore, useAtomValue } from 'jotai';
import type { NodeMetadata } from '../../types';
import type { LinuxOnlyNote, MissingToolsChoice } from '../issues/MissingToolsDialog';
import type { ImportDraft } from '../workflow/readWorkflowFile';

export const MODALS = {
  export: { component: lazy(() => import('../../components/modals/ExportModal')) },
  import: { component: lazy(() => import('../../components/modals/ImportModal')) },
  outputDiff: { component: lazy(() => import('../../components/modals/OutputDiffModal')) },
  bulkParams: { component: lazy(() => import('../../components/modals/BulkParamModal')) },
  doctor: { component: lazy(() => import('../../components/modals/WorkflowDoctorModal')) },
  batchSheet: { component: lazy(() => import('../../components/modals/BatchSampleSheetModal')) },
  gettingStarted: { component: lazy(() => import('../../components/modals/GettingStartedModal')) },
  shortcuts: { component: lazy(() => import('../../components/ui/KeyboardShortcutsModal')) },
  openWorkflow: { component: lazy(() => import('../../components/modals/OpenWorkflowModal')) },
  toolAtlas: { component: lazy(() => import('../../components/modals/ToolAtlas')) },
  missingTools: { component: lazy(() => import('../issues/MissingToolsDialog')) },
  recentlyClosed: { component: lazy(() => import('../workflow/RecentlyClosedDialog')) },
  share: { component: lazy(() => import('../../collab/ShareDialog')) },
  invite: { component: lazy(() => import('../../collab/InviteDialog')) },
  versions: { component: lazy(() => import('../versions/VersionsDialog')) },
  audit: { component: lazy(() => import('../auditLog/AuditLogDialog')) },
} as const;

export type ModalId = keyof typeof MODALS;

/** What a modal is opened with. The others take nothing: they show the open workflow. */
export interface ModalArgs {
  /** The nodes to edit together: the selection when the dialog opened. */
  bulkParams: { nodeIds: readonly string[] };
  /** Opens on what an AI did, or on everything when left out. */
  audit: { assistantOnly: boolean } | undefined;
  /** What a dropped file put into the dialog; the dialog is empty when left out. */
  import: ImportDraft | undefined;
  /** The two runs the comparison opens on; the newest comparable runs when left out. */
  outputDiff: { leftRunId?: string; rightRunId?: string };
  /** How the Atlas adds a node; it shows the shell's catalogue. */
  toolAtlas: { onAddNode: (meta: NodeMetadata) => void };
  /** The tools a run would need installed, and where the person's answer goes. */
  missingTools: {
    tools: readonly string[]; installable: boolean; environmentPresent?: boolean;
    unproven?: boolean; refused?: readonly (readonly string[])[];
    linuxOnly?: readonly LinuxOnlyNote[]; onChoice: (choice: MissingToolsChoice) => void;
  };
}

type ArgsOf<Id extends ModalId> = Id extends keyof ModalArgs ? ModalArgs[Id] : undefined;

export interface OpenModal<Id extends ModalId = ModalId> {
  id: Id;
  args: ArgsOf<Id>;
}

const store = getDefaultStore();

/** The modal that is open, if any. */
export const activeModalAtom = atom<OpenModal | null>(null);

// An argument that may be undefined may also be left out.
type OpenArgs<Id extends ModalId> = Id extends keyof ModalArgs
  ? undefined extends ModalArgs[Id] ? [ModalArgs[Id]?] : [ModalArgs[Id]]
  : [];

/** Opens a modal; the ones listed in ModalArgs take their arguments here. */
export function openModal<Id extends ModalId>(id: Id, ...args: OpenArgs<Id>): void {
  store.set(activeModalAtom, { id, args: args[0] } as OpenModal);
}

export function closeModal(id: ModalId): void {
  if (store.get(activeModalAtom)?.id === id) store.set(activeModalAtom, null);
}

export function useActiveModal(): OpenModal | null {
  return useAtomValue(activeModalAtom, { store });
}
