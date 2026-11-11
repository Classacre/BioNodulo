// Connects the backend event stream to the runs and logs stores for as long
// as the shell is mounted. The work happens in features/runs/bindRunEvents.

import { useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { onEvent } from '../../api/events';
import { bindRunEvents } from '../../features/runs/bindRunEvents';

type SubscribeRunEvents = (handler: (message: unknown) => void) => () => void;

export function useWorkflowMessages(subscribe: SubscribeRunEvents = onEvent): void {
  const { t } = useTranslation();
  useEffect(() => bindRunEvents(t, subscribe), [t, subscribe]);
}
