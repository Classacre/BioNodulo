import i18n from '../../i18n';
import { COMMAND_GROUPS } from '../../state/commandPalette';
import { toast } from '../../state/notifications';
import { hasNodes } from '../context';
import type { Command } from '../registry';

export const EDIT_COMMANDS: Command[] = [
  {
    id: 'edit.bulkParams',
    titleKey: 'commandPalette.commands.edit.bulkParams',
    descriptionKey: 'commandPalette.commands.edit.bulkParamsDescription',
    group: COMMAND_GROUPS.Edit,
    enabled: ctx => ctx.hasSelection,
    run: ctx => {
      const selected = ctx.canvas?.getSelectedNodeIds() ?? [];
      if (selected.length < 2) {
        toast.info(i18n.t('paramBulk.selectAtLeastTwo'));
        return;
      }
      ctx.services.openDialog('bulkParams');
    },
  },
  {
    id: 'canvas.undo',
    titleKey: 'commandPalette.commands.edit.undo',
    group: COMMAND_GROUPS.Edit,
    defaultBinding: 'Mod+Z',
    scope: 'canvas',
    enabled: ctx => ctx.services.canUndo(),
    run: ctx => ctx.services.undo(),
  },
  {
    id: 'canvas.redo',
    titleKey: 'commandPalette.commands.edit.redo',
    group: COMMAND_GROUPS.Edit,
    defaultBinding: 'Mod+Y',
    scope: 'canvas',
    enabled: ctx => ctx.services.canRedo(),
    run: ctx => ctx.services.redo(),
  },
  {
    // The second redo key, kept as a command of its own so each key can be
    // rebound separately. The palette lists Redo once.
    id: 'canvas.redoAlternate',
    titleKey: 'commandPalette.commands.edit.redoAlternate',
    group: COMMAND_GROUPS.Edit,
    defaultBinding: 'Mod+Shift+Z',
    scope: 'canvas',
    palette: false,
    enabled: ctx => ctx.services.canRedo(),
    run: ctx => ctx.services.redo(),
  },
  {
    id: 'edit.autoLayout',
    titleKey: 'commandPalette.commands.edit.autoLayout',
    descriptionKey: 'commandPalette.commands.edit.autoLayoutDescription',
    group: COMMAND_GROUPS.Edit,
    enabled: hasNodes,
    run: ctx => { ctx.canvas?.autoLayout(); },
  },
];
