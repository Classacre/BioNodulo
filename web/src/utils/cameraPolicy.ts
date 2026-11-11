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

/**
 * Frames a shared workflow once, when collaboration fills a tab that opened
 * with no nodes (joining a room, following someone, opening an invite that
 * carried no definition). The returned function is told about every remote
 * change of the node list. A tab that opened with nodes, or has gained some by
 * the time the room's arrive, and a remote change without nodes leave the
 * camera alone; the user's own edits never reach it.
 */
export function createRemoteFillFit(
  tabStartsEmpty: boolean,
  requestFit: () => void,
): (tabNodeCount: number, remoteNodeCount: number) => void {
  let armed = tabStartsEmpty;
  return (tabNodeCount, remoteNodeCount) => {
    if (!armed) return;
    if (tabNodeCount > 0) {
      armed = false;
      return;
    }
    if (remoteNodeCount === 0) return;
    armed = false;
    requestFit();
  };
}
