// The verified files of a step's last cloud run, picked in the header of the step.
import { useMemo } from 'react';
import { useAtomValue, useSetAtom } from 'jotai';
import { selectAtom } from 'jotai/utils';
import { cloudNodeOutputsAtom, cloudPreviewSelectionAtom } from '../../state/cloudPreview';
import { cloudConfigAtom } from '../../state/appAtoms';
import { cloudInviteSessionAtom } from '../../auth/inviteSession';
import { cloudLogStorageKey } from '../../hooks/cloud/useCloudLogStorage';
import type { CloudPreviewOutput } from '../../utils/cloudPreview';

type CloudNodeOutputs = { runId: string; outputs: CloudPreviewOutput[] };

// Both maps are republished whole (every run update, every workflow edit),
// with fresh entry objects, so a node compares its own entry by content and
// re-renders only when that changed.
function sameCloudOutputs(a: CloudNodeOutputs | undefined, b: CloudNodeOutputs | undefined): boolean {
  if (a === b) return true;
  if (!a || !b || a.runId !== b.runId || a.outputs.length !== b.outputs.length) return false;
  return a.outputs.every((output, index) => JSON.stringify(output) === JSON.stringify(b.outputs[index]));
}

/** Header-sized picker preserves the template node geometry after cloud runs. */
export default function CloudNodePreviewMenu({ nodeId }: { nodeId: string }) {
  const cloud = useAtomValue(useMemo(
    () => selectAtom(cloudNodeOutputsAtom, outputs => outputs[nodeId], sameCloudOutputs),
    [nodeId],
  ));
  const config = useAtomValue(cloudConfigAtom);
  const invite = useAtomValue(cloudInviteSessionAtom);
  const openCloudPreview = useSetAtom(cloudPreviewSelectionAtom);
  const scope = !invite || invite.member ? cloudLogStorageKey(config?.user?.id, config?.team?.id) : null;
  if (!cloud || !scope) return null;
  return <select className="nodrag nopan" value="" aria-label={`Preview verified outputs for ${nodeId}`}
    title={`Verified outputs from run ${cloud.runId.slice(0, 8)}`}
    style={{ flex: '0 0 56px', width: 56, maxWidth: 56, height: 22, fontSize: 10, color: 'var(--text)', background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 4 }}
    onChange={event => {
      const output = cloud.outputs.find(candidate => candidate.key === event.target.value);
      if (output) openCloudPreview({ runId: cloud.runId, output, scope });
    }}>
    <option value="">View…</option>
    {cloud.outputs.map(output => <option key={output.key} value={output.key}>{output.name}</option>)}
  </select>;
}
