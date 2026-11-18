import type { FlowPoint } from '../../components/canvas/canvasModel';
import { openQuickAdd } from '../../features/canvasInput/quickAdd';
import { COMMAND_GROUPS } from '../../state/commandPalette';
import type { Command } from '../registry';

function pointOf(args: unknown): FlowPoint | null {
  const at = typeof args === 'object' && args !== null ? (args as { at?: FlowPoint }).at : undefined;
  return at && Number.isFinite(at.x) && Number.isFinite(at.y) ? at : null;
}

export const QUICK_ADD_COMMANDS: Command[] = [
  {
    // Opens the node search at `at` (a canvas menu passes the point it was
    // opened on), else in the middle of the visible canvas. No default key:
    // the gestures are a double-click on the canvas and a link let go of there.
    id: 'canvas.quickAdd',
    titleKey: 'commandPalette.commands.canvas.quickAdd',
    descriptionKey: 'commandPalette.commands.canvas.quickAddDescription',
    group: COMMAND_GROUPS.Edit,
    icon: 'plus',
    run: (ctx, args) => {
      const canvas = ctx.canvas;
      if (!canvas) return;
      const rect = canvas.getViewportRect();
      const flow = pointOf(args) ?? (rect ? { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 } : null);
      if (flow) openQuickAdd({ flow });
    },
  },
];
