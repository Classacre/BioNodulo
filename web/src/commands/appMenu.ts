// The application menu as data: five menus of command ids. The menu button
// (components/layout/AppMenu.tsx) turns an id into a row through the command
// registry, so a title, a shortcut, a visibility rule and an enabled rule are
// stated once, where the command is defined.

import { HELP_MENU_IDS } from './definitions/help';

/** Between two groups of a menu. */
export const SEPARATOR = '-';

export interface AppSubmenu {
  /** Unique within its menu. */
  id: string;
  titleKey: string;
  items: readonly AppMenuEntry[];
}

/** One row per theme palette; the menu stays open while palettes are tried. */
export interface AppPaletteList {
  id: string;
  titleKey: string;
  palettes: true;
}

/** A command id, SEPARATOR, a submenu or the palette list. */
export type AppMenuEntry = string | AppSubmenu | AppPaletteList;

export interface AppMenuSection {
  id: 'file' | 'edit' | 'view' | 'run' | 'help';
  titleKey: string;
  items: readonly AppMenuEntry[];
}

export const APP_MENU: readonly AppMenuSection[] = [
  {
    id: 'file',
    titleKey: 'appMenu.file',
    items: [
      'workflow.new', 'workflow.open', 'workflow.import', 'workflow.export', 'workflow.saveCopy',
      SEPARATOR,
      'tabs.reopenClosed', 'workflow.duplicateTab', 'workflow.closeTab',
      SEPARATOR,
      'workflow.autoName', 'workflow.copyShareUrl',
      SEPARATOR,
      'settings.toggle',
    ],
  },
  {
    id: 'edit',
    titleKey: 'appMenu.edit',
    items: [
      'canvas.undo', 'canvas.redo',
      SEPARATOR,
      'canvas.cut', 'canvas.copy', 'canvas.paste', 'canvas.pasteWithLinks', 'canvas.duplicate', 'canvas.delete',
      'canvas.selectAll',
      SEPARATOR,
      'canvas.quickAdd', 'canvas.rename', 'canvas.group', 'canvas.ungroup',
      {
        id: 'align',
        titleKey: 'appMenu.align',
        items: [
          'canvas.align.left', 'canvas.align.centerH', 'canvas.align.right',
          'canvas.align.top', 'canvas.align.centerV', 'canvas.align.bottom',
          SEPARATOR,
          'canvas.distribute.h', 'canvas.distribute.v',
        ],
      },
      {
        id: 'node',
        titleKey: 'appMenu.node',
        items: ['canvas.mute', 'canvas.bypass', 'canvas.pin', 'canvas.collapse'],
      },
      SEPARATOR,
      'edit.bulkParams', 'workflow.insertSnippet', 'workflow.saveSnippet', 'edit.autoLayout',
    ],
  },
  {
    id: 'view',
    titleKey: 'appMenu.view',
    items: [
      'view.fitAll', 'view.fitSelection', 'view.zoom100',
      SEPARATOR,
      'view.toggleMinimap', 'view.toggleSnapGrid', 'view.toggleLinks', 'view.toggleLockViewport', 'view.focusMode',
      SEPARATOR,
      { id: 'theme', titleKey: 'appMenu.theme', palettes: true },
      SEPARATOR,
      // In the order of their keys (Ctrl+1 to Ctrl+4), which the rail's order does not follow.
      'rail.workspace', 'rail.nodes', 'rail.templates', 'rail.environment', 'rail.runtimeArtifacts', 'rail.compute',
      'console.toggle', 'runs.toggle', 'ai.open', 'inspector.toggle', 'issues.toggle', 'issues.next',
      SEPARATOR,
      'commandPalette.open',
    ],
  },
  {
    id: 'run',
    titleKey: 'appMenu.run',
    items: [
      'workflow.run', 'run.stop', 'workflow.runSelected', 'workflow.runOnCloud', 'workflow.batchSheet',
      SEPARATOR,
      'workflow.doctor', 'cache.toggle', 'cache.clear', 'queue.clear', 'logs.clear',
    ],
  },
  { id: 'help', titleKey: 'appMenu.help', items: HELP_MENU_IDS },
];

/**
 * Ids the menu already lists for commands that a later part of the editor
 * registers (saving a copy, reopening a closed tab). Until then the rows are
 * skipped like any unregistered id. Whoever registers one of them removes it
 * from this list.
 */
export const LATER_IDS: readonly string[] = ['workflow.saveCopy', 'tabs.reopenClosed'];

let menuButton: HTMLElement | null = null;

/** The menu button, while it is on screen, so the command that focuses the menu can reach it. */
export function setAppMenuButton(element: HTMLElement | null): void {
  menuButton = element;
}

export function focusAppMenuButton(): void {
  menuButton?.focus();
}

/** Every command id the menu names, submenus included. */
export function appMenuCommandIds(entries: readonly AppMenuEntry[] = APP_MENU.flatMap(section => section.items)): string[] {
  return entries.flatMap(entry => {
    if (typeof entry === 'string') return entry === SEPARATOR ? [] : [entry];
    return 'items' in entry ? appMenuCommandIds(entry.items) : [];
  });
}

/**
 * The entries that have something to show: command ids `isVisible` accepts,
 * submenus that still hold a row, and the separators that still divide two
 * groups (none first, none last, never two in a row).
 */
export function visibleEntries(entries: readonly AppMenuEntry[], isVisible: (commandId: string) => boolean): AppMenuEntry[] {
  const shown: AppMenuEntry[] = [];
  for (const entry of entries) {
    if (entry === SEPARATOR) {
      if (shown.length > 0 && shown[shown.length - 1] !== SEPARATOR) shown.push(entry);
    } else if (typeof entry === 'string') {
      if (isVisible(entry)) shown.push(entry);
    } else if ('items' in entry) {
      const items = visibleEntries(entry.items, isVisible);
      if (items.length > 0) shown.push({ ...entry, items });
    } else {
      shown.push(entry);
    }
  }
  if (shown[shown.length - 1] === SEPARATOR) shown.pop();
  return shown;
}
