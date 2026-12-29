import { useAtomValue } from 'jotai';
import { useCloudLogStorage } from '../../hooks/cloud/useCloudLogStorage';
import { logsAtom, setLogs } from '../../state/logs';

/**
 * Keeps a capped tail of the hosted editor's console across reloads, for the
 * signed-in user and team only. Renders nothing; it is a leaf so that a log
 * line re-renders this and not the editor shell.
 */
export function CloudLogPersistence({ storageKey }: { storageKey: string | null }): null {
  const logs = useAtomValue(logsAtom);
  useCloudLogStorage(true, storageKey, logs, setLogs);
  return null;
}
