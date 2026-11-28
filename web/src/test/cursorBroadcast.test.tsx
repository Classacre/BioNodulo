// Where this person points goes to the open room, at most once a frame; with
// no room open a pointer move costs nothing.

import { act, renderHook } from '@testing-library/react';
import { ReactFlowProvider } from '@xyflow/react';
import type { MouseEvent, ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Awareness } from 'y-protocols/awareness';
import * as Y from 'yjs';
import { attachAwareness } from '../collab/awarenessStore';
import { useCursorBroadcast } from '../components/canvas/hooks/useCanvasPresence';

const wrapper = ({ children }: { children: ReactNode }) => <ReactFlowProvider>{children}</ReactFlowProvider>;
const move = (x: number, y: number) => ({ clientX: x, clientY: y }) as MouseEvent;

let detach: (() => void) | null = null;
afterEach(() => {
  detach?.();
  detach = null;
  vi.restoreAllMocks();
});

describe('the pointer of this person', () => {
  it('asks for no frame and reads no position while no room is open', () => {
    const frames = vi.spyOn(window, 'requestAnimationFrame');
    const { result } = renderHook(() => useCursorBroadcast(), { wrapper });
    for (let i = 0; i < 20; i += 1) result.current.onMouseMove(move(i, i));
    expect(frames).not.toHaveBeenCalled();
  });

  it('is written into the open room once a frame', () => {
    const awareness = new Awareness(new Y.Doc());
    detach = attachAwareness(awareness, { id: 'me', name: 'Me', color: '#111', sessionId: 's-me', workflowId: 'wf' });
    const queued: FrameRequestCallback[] = [];
    vi.spyOn(window, 'requestAnimationFrame').mockImplementation(callback => { queued.push(callback); return queued.length; });
    const { result } = renderHook(() => useCursorBroadcast(), { wrapper });
    result.current.onMouseMove(move(10, 20));
    result.current.onMouseMove(move(30, 40));
    expect(queued).toHaveLength(1);
    act(() => queued[0](0));
    expect(awareness.getLocalState()?.cursor).toMatchObject({ x: 30, y: 40, visible: true });
  });
});
