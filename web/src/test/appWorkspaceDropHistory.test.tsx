import { act, renderHook } from '@testing-library/react';
import { useRef, useState } from 'react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { useMediaPaste } from '../features/canvasInput/useMediaPaste';
import { useOwnedWorkflowHistory } from '../hooks/workflow/useOwnedWorkflowHistory';
import { setLanguage } from '../i18n';
import { toast } from '../state/notifications';
import type { ObjectInfo, Workflow } from '../types';

const mocks = vi.hoisted(() => ({ apiPost: vi.fn() }));
vi.mock('../api/client', async importOriginal => ({
  ...await importOriginal<typeof import('../api/client')>(),
  apiPost: mocks.apiPost,
}));

const inputFile = {
  input_file: { id: 'input_file', display_name: 'Input File', category: 'io',
    input_types: { required: { file: { type: 'STRING', default: '' } } }, return_types: ['FILE'] },
} as unknown as ObjectInfo;

function graph(): Workflow {
  return { id: 'paste', name: 'Paste', app: 'bionodulo', version: '2.0', outputs: {},
    nodes: [{ id: 'kept', type: 'debug', position: [0, 0], params: {} }], edges: [] };
}

function paste(target: EventTarget, files: File[]): ClipboardEvent {
  const event = new Event('paste', { bubbles: true, cancelable: true }) as ClipboardEvent;
  Object.defineProperty(event, 'clipboardData', {
    value: { items: files.map(file => ({ kind: 'file', getAsFile: () => file })) },
  });
  target.dispatchEvent(event);
  return event;
}

function setup(objectInfo: ObjectInfo = inputFile) {
  return renderHook(() => {
    const [workflow, setWorkflow] = useState(graph);
    const history = useOwnedWorkflowHistory({
      owner: 'owner', documentId: 'paste', workflow, getViewport: () => undefined,
      apply: patch => setWorkflow(current => ({ ...current, ...patch })),
    });
    const activeWorkflowRef = useRef(workflow);
    activeWorkflowRef.current = workflow;
    useMediaPaste({ objectInfo, target: { activeWorkflowRef, commitHistoryPatch: history.commitPatch } });
    return { workflow, history };
  });
}

// What a pasted file becomes loads with the first one.
beforeAll(async () => { await import('../features/canvasInput/workspaceFileNodes'); });
beforeEach(async () => {
  await setLanguage('en');
  mocks.apiPost.mockReset();
});
afterEach(() => { vi.restoreAllMocks(); });

describe('pasting a file on the page', () => {
  it('uploads it and adds an Input File node that reads it, as one undo step', async () => {
    mocks.apiPost.mockResolvedValue({ path: 'uploads/cells.png', original_name: 'cells.png', content_type: 'image/png' });
    const success = vi.spyOn(toast, 'success');
    const { result } = setup();

    let event: ClipboardEvent | undefined;
    await act(async () => { event = paste(document.body, [new File(['x'], 'cells.png')]); });
    await vi.waitFor(() => expect(result.current.workflow.nodes).toHaveLength(2));

    expect(event!.defaultPrevented).toBe(true);
    expect(mocks.apiPost).toHaveBeenCalledWith('/api/workspace/upload', undefined, { body: expect.any(FormData) });
    expect(result.current.workflow.nodes[1]).toMatchObject({ type: 'input_file', params: { file: 'uploads/cells.png' }, ui: { title: 'cells.png' } });
    expect(success).toHaveBeenCalledWith('Pasted file added', { message: 'cells.png (image/png)' });
    act(() => result.current.history.undo());
    expect(result.current.workflow.nodes.map(node => node.id)).toEqual(['kept']);
  });

  it('leaves a paste into a text field to the field', async () => {
    const { result } = setup();
    const field = document.createElement('textarea');
    document.body.append(field);
    let event: ClipboardEvent | undefined;
    await act(async () => { event = paste(field, [new File(['x'], 'notes.txt')]); });

    expect(event!.defaultPrevented).toBe(false);
    expect(mocks.apiPost).not.toHaveBeenCalled();
    expect(result.current.workflow.nodes).toHaveLength(1);
    field.remove();
  });

  it('says so, and uploads nothing, when the catalogue has no Input File node', async () => {
    const warning = vi.spyOn(toast, 'warning');
    setup({});
    await act(async () => { paste(document.body, [new File(['x'], 'cells.png')]); });

    expect(warning).toHaveBeenCalledOnce();
    expect(mocks.apiPost).not.toHaveBeenCalled();
  });
});
