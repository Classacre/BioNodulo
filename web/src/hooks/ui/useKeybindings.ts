import { useCallback, useMemo, useSyncExternalStore } from 'react';
import {
  eventToKeybinding,
  findKeybindingConflicts,
  getKeybindingsSnapshot,
  keybindingMatchesEvent,
  resetAllKeybindings,
  resetKeybinding,
  setKeybinding,
  subscribeKeybindings,
} from '../../state/keybindings';

export function useKeybindings() {
  const bindings = useSyncExternalStore(
    subscribeKeybindings,
    getKeybindingsSnapshot,
    getKeybindingsSnapshot,
  );

  const conflicts = useMemo(() => findKeybindingConflicts(bindings), [bindings]);
  const conflictActionIds = useMemo(() => {
    const ids = new Set<string>();
    conflicts.forEach(conflict => conflict.actionIds.forEach(id => ids.add(id)));
    return ids;
  }, [conflicts]);

  const getBinding = useCallback((id: string) => {
    return bindings.find(binding => binding.id === id)?.binding ?? null;
  }, [bindings]);

  const hasConflict = useCallback((id: string) => conflictActionIds.has(id), [conflictActionIds]);

  const getConflictsForAction = useCallback((id: string) => {
    return conflicts.filter(conflict => conflict.actionIds.includes(id));
  }, [conflicts]);

  return {
    bindings,
    conflicts,
    getBinding,
    hasConflict,
    getConflictsForAction,
    setBinding: setKeybinding,
    resetBinding: resetKeybinding,
    resetAll: resetAllKeybindings,
    eventToKeybinding,
    keybindingMatchesEvent,
  };
}
