import { useEffect } from 'react';
import { registerCommandItems, type CommandItem } from '../../state/commandPalette';

export function useRegisteredCommands(sourceId: string, items: CommandItem[]) {
  useEffect(() => registerCommandItems(sourceId, items), [items, sourceId]);
}
