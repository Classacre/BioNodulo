// One camera policy for the editor canvas. The camera moves only when the user
// asks for it (fit, focus, zoom) or when a whole workflow is opened; adding a
// node never moves it, and an automatic fit never magnifies past 100 %.

/** Fit every node: Fit view, auto-arrange, opening a template or an import. */
export const FIT_ALL = { padding: 0.2, maxZoom: 1, duration: 220 } as const;

/** Frame one node (search result, issue link, follow). */
export const FIT_NODE = { padding: 0.6, maxZoom: 1, duration: 240 } as const;

/** Where an empty workflow opens: the flow origin at 100 %. */
export const DEFAULT_VIEWPORT = { x: 0, y: 0, zoom: 1 } as const;

/**
 * Whether opening a workflow should fit it. An empty workflow must not: React
 * Flow keeps a fit requested before any node is measured and runs it when the
 * first node appears, which is exactly the zoom jump on "add first node".
 */
export function shouldFitOnOpen(nodeCount: number): boolean {
  return nodeCount > 0;
}
