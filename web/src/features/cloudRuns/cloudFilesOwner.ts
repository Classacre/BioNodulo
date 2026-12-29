// Whose cloud files the Files panel lists and the preview window shows. A name
// that is not this one any more belongs to a former account or team.
import { useAtomValue } from 'jotai';
import { cloudInviteSessionAtom } from '../../auth/inviteSession';
import { getMcpRuntime } from '../../mcp/runtime';
import { authUserAtom, cloudAccountReadyAtom, cloudConfigAtom } from '../../state/appAtoms';

const runtimeIdentities = new WeakMap<object, number>();
let nextRuntimeIdentity = 0;
function runtimeIdentity(runtime: object | undefined): number | null {
  if (!runtime) return null;
  if (!runtimeIdentities.has(runtime)) runtimeIdentities.set(runtime, ++nextRuntimeIdentity);
  return runtimeIdentities.get(runtime)!;
}

export function useCloudFilesOwner(): { owner: string; allowed: boolean } {
  const authUser = useAtomValue(authUserAtom);
  const config = useAtomValue(cloudConfigAtom);
  const invite = useAtomValue(cloudInviteSessionAtom);
  const runtime = getMcpRuntime();
  const nonMemberInvite = Boolean(invite && !invite.member);
  const accountReady = useAtomValue(cloudAccountReadyAtom);
  // In the desktop app only a cloud account has files there, a name for sharing has none.
  const allowed = !nonMemberInvite && Boolean(runtime
    || (config?.editorMode ? authUser || (config.user?.id && config.team?.id) : accountReady));
  const owner = JSON.stringify([authUser?.id, config?.user?.id, config?.team?.id, runtime?.teamId,
    runtimeIdentity(runtime), nonMemberInvite, config?.editorMode]);
  return { owner, allowed };
}
