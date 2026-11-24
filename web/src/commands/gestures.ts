import { isApplePlatform } from '../state/keybindings';

// Mouse and touchpad gestures of the canvas. They are fixed by the canvas
// (React Flow props in components/canvas/WorkflowCanvas.tsx and the Quick Add
// handlers), not commands, so they cannot be rebound; the shortcut sheet lists
// them after the commands so the sheet covers everything the editor answers to.

export interface Gesture {
  id: string;
  /** What the gesture does. */
  labelKey: string;
  /** How to make it, with "Scroll to pan" on (the default); `{{mod}}` is the zoom modifier. */
  gestureKey: string;
  /** How to make it with "Scroll to pan" off, where that differs. */
  scrollZoomsGestureKey?: string;
}

export const GESTURES: readonly Gesture[] = [
  {
    id: 'pan',
    labelKey: 'gestures.pan',
    gestureKey: 'gestures.panHow',
    scrollZoomsGestureKey: 'gestures.panHowScrollZooms',
  },
  {
    id: 'zoom',
    labelKey: 'gestures.zoom',
    gestureKey: 'gestures.zoomHow',
    scrollZoomsGestureKey: 'gestures.zoomHowScrollZooms',
  },
  { id: 'marquee', labelKey: 'gestures.marquee', gestureKey: 'gestures.marqueeHow' },
  { id: 'addToSelection', labelKey: 'gestures.addToSelection', gestureKey: 'gestures.addToSelectionHow' },
  { id: 'addNode', labelKey: 'gestures.addNode', gestureKey: 'gestures.addNodeHow' },
  { id: 'addAndConnect', labelKey: 'gestures.addAndConnect', gestureKey: 'gestures.addAndConnectHow' },
  { id: 'nudge', labelKey: 'gestures.nudge', gestureKey: 'gestures.nudgeHow' },
  { id: 'duplicateDrag', labelKey: 'gestures.duplicateDrag', gestureKey: 'gestures.duplicateDragHow' },
  { id: 'renameTitle', labelKey: 'gestures.renameTitle', gestureKey: 'gestures.renameTitleHow' },
  { id: 'nextField', labelKey: 'gestures.nextField', gestureKey: 'gestures.nextFieldHow' },
  { id: 'finishField', labelKey: 'gestures.finishField', gestureKey: 'gestures.finishFieldHow' },
];

/** The way to make a gesture under the current scroll setting. */
export function gestureHowKey(gesture: Gesture, panOnScroll: boolean): string {
  return !panOnScroll && gesture.scrollZoomsGestureKey ? gesture.scrollZoomsGestureKey : gesture.gestureKey;
}

/** The key that turns scrolling into zooming on the canvas (React Flow's default). */
export function zoomModifierName(): string {
  return isApplePlatform() ? 'Cmd' : 'Ctrl';
}
