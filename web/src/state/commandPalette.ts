import { useSyncExternalStore } from 'react';

// Canonical command groups, in display order. A command names one of these so
// the palette and the shortcuts editor render groups in a stable order with
// translated labels.
export const COMMAND_GROUPS = {
  Workflow: 'Workflow',
  Edit: 'Edit',
  View: 'View',
  Panels: 'Panels',
  Tools: 'Tools',
  Appearance: 'Appearance',
  Collaboration: 'Collaboration',
  Help: 'Help',
} as const;

export type CommandGroup = (typeof COMMAND_GROUPS)[keyof typeof COMMAND_GROUPS];

export const COMMAND_GROUP_ORDER: readonly CommandGroup[] = [
  COMMAND_GROUPS.Workflow,
  COMMAND_GROUPS.Edit,
  COMMAND_GROUPS.View,
  COMMAND_GROUPS.Panels,
  COMMAND_GROUPS.Tools,
  COMMAND_GROUPS.Appearance,
  COMMAND_GROUPS.Collaboration,
  COMMAND_GROUPS.Help,
];

/** Translation key of each group's heading. */
export const COMMAND_GROUP_LABELS: Record<CommandGroup, string> = {
  Workflow: 'commandPalette.groups.workflow',
  Edit: 'commandPalette.groups.edit',
  View: 'commandPalette.groups.view',
  Panels: 'commandPalette.groups.panels',
  Tools: 'commandPalette.groups.tools',
  Appearance: 'commandPalette.groups.appearance',
  Collaboration: 'commandPalette.groups.collaboration',
  Help: 'commandPalette.groups.help',
};

const listeners = new Set<() => void>();
let open = false;

export function setCommandPaletteOpen(next: boolean): void {
  if (open === next) return;
  open = next;
  listeners.forEach(listener => listener());
}

export function openCommandPalette(): void {
  setCommandPaletteOpen(true);
}

export function closeCommandPalette(): void {
  setCommandPaletteOpen(false);
}

export function toggleCommandPalette(): void {
  setCommandPaletteOpen(!open);
}

export function subscribeCommandPalette(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function isCommandPaletteOpen(): boolean {
  return open;
}

export function useCommandPaletteOpen(): boolean {
  return useSyncExternalStore(subscribeCommandPalette, isCommandPaletteOpen, isCommandPaletteOpen);
}
