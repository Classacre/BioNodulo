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
    defaultBinding: 'Shift+1',
    scope: 'canvas',
    run: ctx => { ctx.canvas?.fitView(); },
  },
  {
    id: 'view.fitSelection',
    titleKey: 'commandPalette.commands.view.fitSelection',
    descriptionKey: 'commandPalette.commands.view.fitSelectionDescription',
    group: COMMAND_GROUPS.View,
    defaultBinding: 'Shift+2',
    scope: 'canvas',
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
    id: 'view.zoom100',
    titleKey: 'commandPalette.commands.view.zoom100',
    group: COMMAND_GROUPS.View,
    defaultBinding: 'Mod+0',
    scope: 'canvas',
    run: ctx => { ctx.canvas?.zoomToActualSize(); },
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
    // While locked, the canvas neither pans nor zooms; Fit and the zoom
    // commands then say so and offer to unlock.
    id: 'view.toggleLockViewport',
    titleKey: 'commandPalette.commands.view.toggleLockViewport',
    group: COMMAND_GROUPS.View,
    run: ctx => ctx.services.toggleSetting('bionodulo.viewportLocked'),
  },
  {
    // Steps out of the subgraph being edited, one level per press. Bindable,
    // but not a palette row: Escape inside the palette closes the palette.
    // An open node log sits on top of the canvas without being modal (the
    // editor's other keys keep working under it), so the same press closes
    // that log first and leaves the subgraph open.
    id: 'canvas.exitSubgraph',
    titleKey: 'commandPalette.commands.view.exitSubgraph',
    group: COMMAND_GROUPS.View,
    defaultBinding: 'Escape',
    scope: 'canvas',
    allowRepeat: false,
    palette: false,
    run: ctx => {
      const store = getDefaultStore();
      if (store.get(nodeLogsTargetAtom) !== null) {
        store.set(nodeLogsTargetAtom, null);
        return;
      }
      ctx.canvas?.exitSubgraph();
    },
  },
];
