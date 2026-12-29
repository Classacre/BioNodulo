import { getDefaultStore } from 'jotai';
import i18n from '../../i18n';
import { foldStatusIsland } from '../../components/layout/status-island/useIslandMode';
import { nodeLogsTargetAtom } from '../../features/runFeedback/runResults';
import { COMMAND_GROUPS } from '../../state/commandPalette';
import { toast } from '../../state/notifications';
import { getSetting } from '../../settings/store';
import { focusAppMenuButton } from '../appMenu';
import type { Command } from '../registry';

export const VIEW_COMMANDS: Command[] = [
  {
    id: 'view.focusMode',
    titleKey: 'commandPalette.commands.view.focusMode',
    descriptionKey: 'commandPalette.commands.view.focusModeDescription',
    group: COMMAND_GROUPS.View,
    keywords: ['enter focus mode', 'exit focus mode', 'toggle focus mode'],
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
    keywords: ['toggle minimap'],
    checked: () => getSetting('bionodulo.showMinimap'),
    run: ctx => ctx.services.toggleSetting('bionodulo.showMinimap'),
  },
  {
    id: 'view.toggleLinks',
    titleKey: 'commandPalette.commands.view.toggleLinks',
    group: COMMAND_GROUPS.View,
    keywords: ['toggle links', 'link visibility', 'hide links'],
    checked: () => !getSetting('bionodulo.linksHidden'),
    run: ctx => ctx.services.toggleSetting('bionodulo.linksHidden'),
  },
  {
    id: 'view.toggleSnapGrid',
    titleKey: 'commandPalette.commands.view.toggleSnapGrid',
    group: COMMAND_GROUPS.View,
    keywords: ['toggle snap-to-grid'],
    checked: () => getSetting('bionodulo.snapToGrid'),
    run: ctx => ctx.services.toggleSetting('bionodulo.snapToGrid'),
  },
  {
    // While locked, the canvas neither pans nor zooms; Fit and the zoom
    // commands then say so and offer to unlock.
    id: 'view.toggleLockViewport',
    titleKey: 'commandPalette.commands.view.toggleLockViewport',
    group: COMMAND_GROUPS.View,
    keywords: ['toggle viewport lock', 'lock view', 'unlock view'],
    checked: () => getSetting('bionodulo.viewportLocked'),
    run: ctx => ctx.services.toggleSetting('bionodulo.viewportLocked'),
  },
  {
    // Keyboard access to the application menu, as F10 gives in a desktop
    // application; Alt on its own does the same (see AppMenu). Bindable only:
    // from the palette there is nothing to gain.
    id: 'view.focusMenu',
    titleKey: 'commandPalette.commands.view.focusMenu',
    group: COMMAND_GROUPS.View,
    defaultBinding: 'F10',
    palette: false,
    // Focus mode hides the top bar the menu button sits in.
    when: ctx => !ctx.focusMode,
    run: () => focusAppMenuButton(),
  },
  {
    // Steps out of the subgraph being edited, one level per press. Bindable,
    // but not a palette row: Escape inside the palette closes the palette.
    // The status island's full panel and an open node log sit on top of the
    // canvas without being modal (the editor's other keys keep working under
    // them), so the same press folds the panel or closes the log first and
    // leaves the subgraph open.
    id: 'canvas.exitSubgraph',
    titleKey: 'commandPalette.commands.view.exitSubgraph',
    group: COMMAND_GROUPS.View,
    defaultBinding: 'Escape',
    scope: 'canvas',
    allowRepeat: false,
    palette: false,
    run: ctx => {
      if (foldStatusIsland()) return;
      const store = getDefaultStore();
      if (store.get(nodeLogsTargetAtom) !== null) {
        store.set(nodeLogsTargetAtom, null);
        return;
      }
      ctx.canvas?.exitSubgraph();
    },
  },
];
