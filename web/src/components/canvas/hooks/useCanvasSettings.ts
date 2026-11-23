// Every canvas setting the canvas reads, with the values derived from them.
// Defaults and allowed values are in settings/schema.ts; the clamps here guard
// values written by older versions.
import { useEffect, useMemo, useState, type CSSProperties } from 'react';
import { BackgroundVariant, ConnectionLineType } from '@xyflow/react';
import { useSetting } from '../../../settings/store';
import { getResolvedPaletteMode } from '../../../state/palettes';
import type { ParamDensity } from '../../../utils/paramVisibility';

const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value));

// React Flow's colorMode + the Background pattern, both driven off the app's
// active palette (the .dark class / data-canvas-pattern attribute it writes on
// <html>). Reactive via a MutationObserver so switching palette re-themes the
// canvas natively — no custom light/dark canvas CSS needed.
function useCanvasChrome(): { colorMode: 'light' | 'dark'; pattern: string } {
  const read = (): { colorMode: 'light' | 'dark'; pattern: string } => ({
    colorMode: getResolvedPaletteMode(),
    pattern: (typeof document !== 'undefined' ? document.documentElement.dataset.canvasPattern : '') || 'dots',
  });
  const [chrome, setChrome] = useState(read);
  useEffect(() => {
    const root = document.documentElement;
    const update = () => setChrome(read());
    const obs = new MutationObserver(update);
    obs.observe(root, { attributes: true, attributeFilter: ['class', 'data-theme', 'data-canvas-pattern'] });
    update();
    return () => obs.disconnect();
  }, []);
  return chrome;
}

export interface CanvasSettings {
  gridSize: number;
  /** Snap grid for React Flow, stable while the grid size is. */
  snapGrid: [number, number];
  showDebugOverlay: boolean;
  showComments: boolean;
  showControls: boolean;
  edgeType: string;
  edgeAnimated: boolean;
  edgeWidth: number;
  edgeArrows: boolean;
  /** Let users drag an edge endpoint off its port; dropping on empty canvas deletes it. */
  edgeReconnectable: boolean;
  defaultNodeShape: string;
  nodeShadow: boolean;
  connectionRadius: number;
  connectionLineType: ConnectionLineType;
  panOnScroll: boolean;
  /** "Lock viewport": no pan or zoom by mouse, wheel, touch or key. */
  viewportLocked: boolean;
  /** Every link is hidden (the Toggle links command). */
  linksHidden: boolean;
  colorMode: 'light' | 'dark';
  /** Background pattern, or null when the grid is off. */
  background: BackgroundVariant | null;
  /** Node appearance applied to the canvas host as CSS variables, so every node picks them up. */
  hostStyle: CSSProperties;
  /** Which parameters a node shows on its body ("Parameters on nodes"). */
  paramDensity: ParamDensity;
}

export function useCanvasSettings(): CanvasSettings {
  // Each setting is its own subscription, so changing a setting the canvas
  // does not read does not re-render it.
  const [showGrid] = useSetting('bionodulo.canvas.showGrid');
  const [rawGridSize] = useSetting('bionodulo.canvas.gridSize');
  const [showDebugOverlay] = useSetting('bionodulo.canvas.debugOverlay');
  const [showComments] = useSetting('bionodulo.canvas.showComments');
  const [showControls] = useSetting('bionodulo.canvas.showControls');
  const [edgeType] = useSetting('bionodulo.canvas.edgeType');
  const [edgeAnimated] = useSetting('bionodulo.canvas.edgeAnimated');
  const [rawEdgeWidth] = useSetting('bionodulo.canvas.edgeWidth');
  const [edgeArrows] = useSetting('bionodulo.canvas.edgeArrows');
  const [edgeReconnectable] = useSetting('bionodulo.canvas.edgeReconnectable');
  const [defaultNodeShape] = useSetting('bionodulo.canvas.nodeShape');
  const [rawNodeRadius] = useSetting('bionodulo.canvas.nodeRadius');
  const [nodeShadow] = useSetting('bionodulo.canvas.nodeShadow');
  const [rawConnectionRadius] = useSetting('bionodulo.canvas.connectionRadius');
  const [bgPatternSetting] = useSetting('bionodulo.canvas.backgroundPattern');
  const [panOnScroll] = useSetting('bionodulo.canvas.panOnScroll');
  const [viewportLocked] = useSetting('bionodulo.viewportLocked');
  const [rawNodeFontSize] = useSetting('bionodulo.canvas.nodeFontSize');
  const [linksHidden] = useSetting('bionodulo.linksHidden');
  const [rawParamDensity] = useSetting('bionodulo.canvas.paramDensity');
  const { colorMode, pattern } = useCanvasChrome();

  const gridSize = clamp(rawGridSize, 4, 200);
  const nodeRadius = clamp(rawNodeRadius, 0, 24);
  const nodeFontSize = clamp(rawNodeFontSize, 9, 18);
  const effectivePattern = bgPatternSetting === 'auto' ? pattern : bgPatternSetting;
  const variant = effectivePattern === 'lines' || effectivePattern === 'grid' ? BackgroundVariant.Lines
    : effectivePattern === 'cross' || effectivePattern === 'mesh' ? BackgroundVariant.Cross
    : BackgroundVariant.Dots;
  const snapGrid = useMemo<[number, number]>(() => [gridSize, gridSize], [gridSize]);
  const hostStyle = useMemo(() => ({
    ['--xy-node-border-radius-default' as string]: `${nodeRadius}px`,
    ['--bio-node-font-size' as string]: `${nodeFontSize}px`,
  }), [nodeRadius, nodeFontSize]);

  return {
    gridSize,
    snapGrid,
    showDebugOverlay,
    showComments,
    showControls,
    edgeType,
    edgeAnimated,
    edgeWidth: clamp(rawEdgeWidth, 1, 8),
    edgeArrows,
    edgeReconnectable,
    defaultNodeShape,
    nodeShadow,
    connectionRadius: clamp(rawConnectionRadius, 8, 80),
    connectionLineType: edgeType === 'smoothstep' ? ConnectionLineType.SmoothStep
      : edgeType === 'step' ? ConnectionLineType.Step
      : edgeType === 'straight' ? ConnectionLineType.Straight
      : ConnectionLineType.Bezier,
    panOnScroll,
    viewportLocked,
    linksHidden,
    colorMode,
    background: showGrid && effectivePattern !== 'none' ? variant : null,
    hostStyle,
    paramDensity: rawParamDensity === 'all' ? 'all' : 'compact',
  };
}
