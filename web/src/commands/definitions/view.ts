import { getDefaultStore } from 'jotai';
import i18n from '../../i18n';
import { nodeLogsTargetAtom } from '../../features/runFeedback/runResults';
import { COMMAND_GROUPS } from '../../state/commandPalette';
import { toast } from '../../state/notifications';
import type { Command } from '../registry';

export const VIEW_COMMANDS: Command[] = [
  {
    id: 'view.focusMode',
    titleKey: 'commandPalette.commands.view.focusMode',
    descriptionKey: 'commandPalette.commands.view.focusModeDescription',
    group: COMMAND_GROUPS.View,
    keywords: ['enter focus mode', 'exit focus mode'],
    defaultBinding: 'Mod+.',
    checked: ctx => ctx.focusMode,
    run: ctx => ctx.services.toggleFocusMode(),
  },
  {
    id: 'view.fitAll',
    titleKey: 'commandPalette.commands.view.fitAll',
    descriptionKey: 'commandPalette.commands.view.fitAllDescription',
    group: COMMAND_GROUPS.View,
    run: ctx => { ctx.canvas?.fitView(); },
  },
  {
    id: 'view.fitSelection',
    titleKey: 'commandPalette.commands.view.fitSelection',
    descriptionKey: 'commandPalette.commands.view.fitSelectionDescription',
    group: COMMAND_GROUPS.View,
    run: ctx => {
      const ids = ctx.canvas?.getSelectedNodeIds() ?? [];
      if (ids.length === 0) {
        toast.info(i18n.t('canvas.selectNodeFirst'));
        return;
      }
      ctx.canvas?.focusNode(ids[0]);
    },
  },
  {
    id: 'view.toggleMinimap',
    titleKey: 'commandPalette.commands.view.toggleMinimap',
    group: COMMAND_GROUPS.View,
    run: ctx => ctx.services.toggleSetting('bionodulo.showMinimap'),
  },
  {
    id: 'view.toggleLinks',
    titleKey: 'commandPalette.commands.view.toggleLinks',
    group: COMMAND_GROUPS.View,
    run: ctx => ctx.services.toggleSetting('bionodulo.linksHidden'),
  },
  {
    id: 'view.toggleSnapGrid',
    titleKey: 'commandPalette.commands.view.toggleSnapGrid',
    group: COMMAND_GROUPS.View,
    run: ctx => ctx.services.toggleSetting('bionodulo.snapToGrid'),
  },
  {
    id: 'view.toggleLockViewport',
    titleKey: 'commandPalette.commands.view.toggleLockViewport',
    group: COMMAND_GROUPS.View,
    run: ctx => ctx.services.toggleSetting('bionodulo.viewportLocked'),
  },
  {
    // Steps out of the subgraph being edited, one level per press. Bindable,
    // but not a palette row: Escape inside the palette closes the palette.
    id: 'canvas.exitSubgraph',
    titleKey: 'commandPalette.commands.view.exitSubgraph',
    group: COMMAND_GROUPS.View,
    defaultBinding: 'Escape',
    scope: 'canvas',
    allowRepeat: false,
    palette: false,
    run: ctx => { ctx.canvas?.exitSubgraph(); },
  },
  {
    // The node log popover is an overlay above the canvas, so while it is open
    // Escape reaches this binding and not the canvas ones: it closes the log
    // and the subgraph stays open. Present only while a log is open.
    id: 'canvas.closeNodeLog',
    titleKey: 'commandPalette.commands.view.closeNodeLog',
    group: COMMAND_GROUPS.View,
    defaultBinding: 'Escape',
    scope: 'modal',
    allowRepeat: false,
    palette: false,
    when: () => getDefaultStore().get(nodeLogsTargetAtom) !== null,
    run: () => { getDefaultStore().set(nodeLogsTargetAtom, null); },
  },
];
