import { COMMAND_GROUPS } from '../../state/commandPalette';
import { openDocs, openExternal, RELEASE_NOTES_URL, REPORT_ISSUE_URL } from '../../utils/links';
import type { Command } from '../registry';

/** What the Help menu lists, in order. */
export const HELP_MENU_IDS = [
  'help.gettingStarted',
  'help.shortcuts',
  'rail.help',
  'help.releaseNotes',
  'help.reportIssue',
] as const;

// A command that opens a page in the browser has the 'external' icon: the Help
// menu shows it, so nothing leaves the editor without saying so.
export const HELP_COMMANDS: Command[] = [
  {
    id: 'help.gettingStarted',
    titleKey: 'commandPalette.commands.help.gettingStarted',
    group: COMMAND_GROUPS.Help,
    icon: 'info',
    keywords: ['getting started', 'quick start', 'recent'],
    run: ctx => ctx.services.openDialog('gettingStarted'),
  },
  {
    // '?' outside a text field, as in most editors. Mod+Shift+/ stays on
    // shortcuts.open, which is the palette's row for the same sheet.
    id: 'help.shortcuts',
    titleKey: 'commandPalette.commands.help.shortcuts',
    group: COMMAND_GROUPS.Help,
    palette: false,
    icon: 'keyboard',
    defaultBinding: 'Shift+/',
    // Layouts that type '?' with another key report it only as the character.
    altBindings: ['Shift+?'],
    run: ctx => ctx.services.openDialog('shortcuts'),
  },
  {
    // The id predates the Help menu: it was the rail's Help button, and stored
    // key bindings refer to it.
    id: 'rail.help',
    titleKey: 'commandPalette.commands.rail.help',
    group: COMMAND_GROUPS.Help,
    icon: 'external',
    defaultBinding: 'Mod+6',
    run: () => openDocs(),
  },
  {
    id: 'help.releaseNotes',
    titleKey: 'commandPalette.commands.help.releaseNotes',
    group: COMMAND_GROUPS.Help,
    icon: 'external',
    keywords: ['changelog', "what's new"],
    run: () => openExternal(RELEASE_NOTES_URL),
  },
  {
    id: 'help.reportIssue',
    titleKey: 'commandPalette.commands.help.reportIssue',
    group: COMMAND_GROUPS.Help,
    icon: 'external',
    keywords: ['bug', 'issue', 'feedback'],
    run: () => openExternal(REPORT_ISSUE_URL),
  },
];
