// Level of detail. Zoomed out below half size, node text is too small to read
// and the fields cost frames while panning, so the canvas draws each node as
// a titled block: the canvas host gets data-lod="low" and node-body.css hides
// the parameter rows, port labels and results (visibility, not display, so no
// node changes size and no link moves), draws the title larger and the links
// wider. Node bodies also drop the connection points of parameters that have
// no link. Only crossing the threshold re-renders anything; panning does not.
import '../../styles/ux/node-body.css';
import { useEffect, useLayoutEffect, useRef, type RefObject } from 'react';
import { atom, useSetAtom } from 'jotai';
import { useStore, useStoreApi, useUpdateNodeInternals, type ReactFlowState } from '@xyflow/react';

/** Below this zoom the canvas draws nodes as titled blocks. */
export const LOD_ZOOM = 0.5;

/** The canvas is zoomed out past LOD_ZOOM. */
export const canvasLowDetailAtom = atom(false);

const zoomedOut = (state: ReactFlowState) => state.transform[2] < LOD_ZOOM;

export default function ZoomLod({ hostRef }: { hostRef: RefObject<HTMLElement | null> }) {
  const low = useStore(zoomedOut);
  const setLowDetail = useSetAtom(canvasLowDetailAtom);
  const store = useStoreApi();
  const updateNodeInternals = useUpdateNodeInternals();
  const wasLow = useRef(false);

  const level = low ? 'low' : 'high';
  useLayoutEffect(() => {
    const host = hostRef.current;
    if (host) host.dataset.lod = level;
    setLowDetail(low);
    const back = wasLow.current && !low;
    wasLow.current = low;
    if (!back) return;
    // A node measured while zoomed out has no bounds for the connection
    // points it did not draw; measure every node once they are back, in one
    // batch, so a link dropped on one of them lands where it is drawn.
    const frame = requestAnimationFrame(() => updateNodeInternals(store.getState().nodes.map(node => node.id)));
    return () => cancelAnimationFrame(frame);
  }, [low, level, hostRef, setLowDetail, store, updateNodeInternals]);
  // When the canvas mounts, the host it sits in gets its ref only after the
  // layout effects of its children, this one included: the level is written
  // again once the host is there.
  useEffect(() => {
    const host = hostRef.current;
    if (host && host.dataset.lod !== level) host.dataset.lod = level;
  }, [level, hostRef]);

  useEffect(() => () => setLowDetail(false), [setLowDetail]);
  return null;
}
