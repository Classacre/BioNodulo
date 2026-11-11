import { COMMAND_GROUPS } from '../../state/commandPalette';
import { openDocs } from '../../utils/links';
import { hostOnly } from '../context';
import type { Command } from '../registry';

export const PANEL_COMMANDS: Command[] = [
  {
    id: 'nodes.search',
    titleKey: 'commandPalette.commands.nodes.search',
    descriptionKey: 'commandPalette.commands.nodes.searchDescription',
    group: COMMAND_GROUPS.Panels,
    defaultBinding: 'Mod+F',
    run: ctx => ctx.services.openNodeSearch(),
  },
  {
    id: 'rail.workspace',
    titleKey: 'commandPalette.commands.rail.workspace',
    group: COMMAND_GROUPS.Panels,
    defaultBinding: 'Mod+1',
    run: ctx => ctx.services.togglePanel('data'),
  },
  {
    id: 'rail.nodes',
    titleKey: 'commandPalette.commands.rail.nodes',
    group: COMMAND_GROUPS.Panels,
    defaultBinding: 'Mod+2',
    run: ctx => ctx.services.togglePanel('nodes'),
  },
  {
    id: 'rail.templates',
    titleKey: 'commandPalette.commands.rail.templates',
    group: COMMAND_GROUPS.Panels,
    defaultBinding: 'Mod+3',
    run: ctx => ctx.services.togglePanel('templates'),
  },
  {
    // The environment manager and runtime artifacts are state of the local
    // machine, which the cloud editor does not have.
    id: 'rail.environment',
    titleKey: 'commandPalette.commands.rail.environment',
    group: COMMAND_GROUPS.Panels,
    defaultBinding: 'Mod+4',
    when: hostOnly,
    run: ctx => ctx.services.togglePanel('environments'),
  },
  {
    id: 'rail.runtimeArtifacts',
    titleKey: 'commandPalette.commands.rail.runtimeArtifacts',
    group: COMMAND_GROUPS.Panels,
    when: hostOnly,
    run: ctx => ctx.services.togglePanel('runtimeArtifacts'),
  },
  {
    // Help is the documentation site, not an in-app panel.
    id: 'rail.help',
    titleKey: 'commandPalette.commands.rail.help',
    group: COMMAND_GROUPS.Panels,
    defaultBinding: 'Mod+6',
    run: () => openDocs(),
  },
  {
    id: 'rail.console',
    titleKey: 'commandPalette.commands.rail.console',
    group: COMMAND_GROUPS.Panels,
    defaultBinding: 'Mod+7',
    run: ctx => ctx.services.toggleConsole(),
  },
  {
    id: 'console.toggle',
    titleKey: 'commandPalette.commands.console.toggle',
    group: COMMAND_GROUPS.Panels,
    defaultBinding: 'Mod+`',
    run: ctx => ctx.services.toggleConsole(),
  },
  {
    id: 'runs.toggle',
    titleKey: 'commandPalette.commands.runs.toggle',
    group: COMMAND_GROUPS.Panels,
    run: ctx => ctx.services.toggleRunsDrawer(),
  },
  {
    // Cloud compute needs an account.
    id: 'rail.compute',
    titleKey: 'commandPalette.commands.rail.compute',
    group: COMMAND_GROUPS.Panels,
    when: ctx => ctx.signedIn,
    run: ctx => ctx.services.togglePanel('compute'),
  },
  {
    // Always available: this panel is where a local user signs in.
    id: 'rail.account',
    titleKey: 'commandPalette.commands.rail.account',
    group: COMMAND_GROUPS.Panels,
    run: ctx => ctx.services.togglePanel('user'),
  },
  {
    id: 'settings.toggle',
    titleKey: 'commandPalette.commands.settings.toggle',
    group: COMMAND_GROUPS.Panels,
    defaultBinding: 'Mod+,',
    run: ctx => ctx.services.togglePanel('settings'),
  },
];
