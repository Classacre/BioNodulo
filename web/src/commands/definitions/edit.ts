import i18n from '../../i18n';
import { COMMAND_GROUPS } from '../../state/commandPalette';
import { toast } from '../../state/notifications';
import { hasNodes } from '../context';
import type { Command } from '../registry';

/**
 * A field of the inspector that holds no edit of its own: the value was
 * committed (Enter keeps the caret there) or never changed, so Ctrl+Z and
 * Ctrl+Y act on the workflow. A field with an edit of its own keeps the keys
 * for its text.
 */
export function isSettledInspectorField(field: HTMLElement): boolean {
  return field.closest('.inspector-param') !== null && field.closest('[data-pending]') === null;
}

/**
 * A title that is open for renaming and still reads as it did: a new frame
 * opens its own by itself, and Ctrl+Z then takes the frame back.
 */
const isUntouchedTitle = (field: HTMLElement) => field instanceof HTMLInputElement
  && field.classList.contains('bio-title-input') && field.value === field.defaultValue;

const leavesUndoToWorkflow = (field: HTMLElement) => isSettledInspectorField(field) || isUntouchedTitle(field);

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
    allowInInputs: leavesUndoToWorkflow,
    enabled: ctx => ctx.services.canUndo(),
    run: ctx => ctx.services.undo(),
  },
  {
    id: 'canvas.redo',
    titleKey: 'commandPalette.commands.edit.redo',
    group: COMMAND_GROUPS.Edit,
    defaultBinding: 'Mod+Y',
    scope: 'canvas',
    allowInInputs: leavesUndoToWorkflow,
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
    allowInInputs: leavesUndoToWorkflow,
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
