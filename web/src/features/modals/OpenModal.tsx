// The registry modal that is open, drawn with what it shows (the open
// workflow, the catalogue, the storage scope the shell publishes) and what it
// does (the command services, read when the modal acts). This module loads
// with the first modal that opens, not with the editor.

import { useMemo } from 'react';
import { useAtomValue } from 'jotai';
import { getCommandContext, type CommandServices } from '../../commands/context';
import { logError } from '../../state/logging';
import { useRuns } from '../../state/runs';
import { nodeCatalogAtom, openWorkflowAtom } from '../../state/openTab';
import { browserStorageScopeAtom } from '../../state/ownership';
import { subgraphNavAtom } from '../../state/subgraphNav';
import type { ObjectInfo, Workflow, WorkflowNode } from '../../types';
import { notifyCodeLoadFailure } from '../../utils/codeLoadNotice';
import { viewPrefix, writeLevelBack } from '../../utils/subgraphView';
import { levelOnScreen } from '../canvasInput/createNode';
import { locateNode } from '../issues/locateNode';
import { useOlderRuns } from '../runs/useOlderRuns';
import { linkedInputs } from './bulkParams';
import { closeModal, MODALS, type ModalArgs, type OpenModal } from './modalRegistry';
import { useBulkParamApply } from './useBulkParamApply';
import { useRestoreVersion } from './useRestoreVersion';

/** What a modal does to the editor, as the shell offers it when the modal acts. */
function editor<K extends keyof CommandServices>(name: K): CommandServices[K] {
  const services = getCommandContext()?.services;
  if (!services) throw new Error(`The editor is not there to ${String(name)}`);
  return services[name];
}

/** Subscribes to the run list only while the comparison is open. */
function OutputDiff({ args, onClose }: { args?: ModalArgs['outputDiff']; onClose: () => void }) {
  const listed = useRuns();
  const older = useOlderRuns();
  const runs = useMemo(() => [...listed, ...older], [listed, older]);
  const Modal = MODALS.outputDiff.component;
  return <Modal runs={runs} initialLeftRunId={args?.leftRunId} initialRightRunId={args?.rightRunId} onClose={onClose} />;
}

/** Edits the nodes selected on the level the canvas shows: inside a group, the steps of that group. */
function BulkParams({ workflow, objectInfo, args, onClose }: {
  workflow: Workflow; objectInfo: ObjectInfo; args: ModalArgs['bulkParams']; onClose: () => void;
}) {
  const nav = useAtomValue(subgraphNavAtom);
  // eslint-disable-next-line react-hooks/exhaustive-deps -- levelOnScreen reads the navigation itself
  const level = useMemo(() => levelOnScreen(workflow), [workflow, nav]);
  const linked = useMemo(() => linkedInputs(level), [level]);
  // Inside a group the canvas names a node after the level it is on.
  const prefix = viewPrefix(level.path);
  const nodeIds = useMemo(() => (
    args.nodeIds.filter(id => id.startsWith(prefix)).map(id => id.slice(prefix.length))), [args.nodeIds, prefix]);
  const commit = (nodes: WorkflowNode[]) => {
    if (level.path.length === 0) return editor('editNodes')(nodes);
    const next = writeLevelBack(workflow.nodes, workflow.edges, level.path, nodes, level.edges);
    return editor('editNodes')(next.nodes, next.edges);
  };
  const { nodes, apply } = useBulkParamApply(level.nodes, nodeIds, commit);
  const Modal = MODALS.bulkParams.component;
  return <Modal nodes={nodes} objectInfo={objectInfo} linked={linked} onApply={apply} onClose={onClose} />;
}

/** The saved versions of the shared workflow; restoring one replaces the open workflow for everyone in the room. */
function Versions({ workflow, onClose }: { workflow: Workflow; onClose: () => void }) {
  const restore = useRestoreVersion(workflow, next => editor('replaceOpenWorkflow')(next));
  const Modal = MODALS.versions.component;
  return <Modal workflowId={workflow.id ?? ''} isOpen onClose={onClose} onRestore={restore} />;
}

function ExclusiveModal({ open, workflow, objectInfo }: { open: OpenModal; workflow: Workflow; objectInfo: ObjectInfo }) {
  const scope = useAtomValue(browserStorageScopeAtom);
  const close = () => closeModal(open.id);
  switch (open.id) {
    case 'export': {
      const Modal = MODALS.export.component;
      return <Modal workflow={workflow} objectInfo={objectInfo} onExported={wf => editor('markExported')(wf)} onClose={close} />;
    }
    case 'import': {
      const Modal = MODALS.import.component;
      return <Modal draft={open.args as ModalArgs['import']} onImport={wf => editor('importWorkflow')(wf)} onClose={close} />;
    }
    case 'outputDiff':
      return <OutputDiff args={open.args as ModalArgs['outputDiff'] | undefined} onClose={close} />;
    case 'bulkParams':
      return <BulkParams workflow={workflow} objectInfo={objectInfo} args={open.args as ModalArgs['bulkParams']} onClose={close} />;
    case 'doctor': {
      const Modal = MODALS.doctor.component;
      return (
        <Modal
          workflow={workflow}
          objectInfo={objectInfo}
          onClose={close}
          onJumpToNode={location => { void locateNode(location); close(); }}
        />
      );
    }
    case 'batchSheet': {
      const Modal = MODALS.batchSheet.component;
      return <Modal workflow={workflow} objectInfo={objectInfo} onSubmit={samples => editor('runSampleSheet')(samples)} onClose={close} />;
    }
    case 'gettingStarted': {
      const Modal = MODALS.gettingStarted.component;
      return <Modal onClose={close} onOpenRecent={entry => editor('openRecentWorkflow')(entry)} />;
    }
    case 'shortcuts': {
      const Modal = MODALS.shortcuts.component;
      return <Modal onClose={close} />;
    }
    case 'openWorkflow': {
      const Modal = MODALS.openWorkflow.component;
      return <Modal onOpen={id => editor('openCloudWorkflow')(id)} onNew={() => editor('newCloudWorkflow')()} onClose={close} />;
    }
    case 'toolAtlas': {
      const Modal = MODALS.toolAtlas.component;
      const args = open.args as ModalArgs['toolAtlas'];
      return <Modal objectInfo={objectInfo} onAddNode={args.onAddNode} onClose={close} />;
    }
    case 'missingTools': {
      const Modal = MODALS.missingTools.component;
      const args = open.args as ModalArgs['missingTools'];
      return (
        <Modal
          tools={args.tools}
          installable={args.installable}
          environmentPresent={args.environmentPresent}
          onChoice={args.onChoice}
          onClose={close}
        />
      );
    }
    case 'share': {
      const Modal = MODALS.share.component;
      return <Modal workflowId={workflow.id ?? null} isOpen onClose={close} />;
    }
    case 'invite': {
      const Modal = MODALS.invite.component;
      return <Modal onClose={close} />;
    }
    case 'versions':
      return <Versions workflow={workflow} onClose={close} />;
    case 'audit': {
      const Modal = MODALS.audit.component;
      return <Modal workflowId={workflow.id ?? ''} isOpen onClose={close} />;
    }
    case 'recentlyClosed': {
      const Modal = MODALS.recentlyClosed.component;
      // Reopening loads code on first use: a reopen whose code cannot be fetched says so.
      const reopen = async (key: string) => { await editor('reopenClosedTab')(key); };
      return (
        <Modal
          scope={scope}
          onReopen={key => {
            reopen(key).catch(err => {
              logError('openModal.reopen', err);
              notifyCodeLoadFailure(err);
            });
          }}
          onClose={close}
        />
      );
    }
  }
}

/** The open registry modal, drawn with the open workflow as the shell last drew it. */
export default function OpenRegistryModal({ open }: { open: OpenModal }) {
  const workflow = useAtomValue(openWorkflowAtom);
  const objectInfo = useAtomValue(nodeCatalogAtom);
  if (!workflow) return null;
  return <ExclusiveModal open={open} workflow={workflow} objectInfo={objectInfo} />;
}
