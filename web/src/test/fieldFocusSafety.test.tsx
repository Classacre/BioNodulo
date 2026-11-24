// The keyboard is in a field of a node only while the user is editing that
// field and can see it, so a key pressed for the canvas never changes a
// parameter. Enter ends the edit and gives the keyboard to the node; Tab
// still moves between the fields of the node; Escape puts the field back; a
// press anywhere else ends the edit and goes on; a field that goes out of
// sight or leaves the page lets go of the keyboard. Every way of ending an
// edit stores it as a blur does: once, as one undo step.
//
// jsdom lays nothing out, so the tests about sight give the canvas and the
// fields their boxes on the screen.
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ReactFlowProvider } from '@xyflow/react';
import { getDefaultStore } from 'jotai';
import { createRef } from 'react';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import '../i18n';
import NodeWidgets from '../components/canvas/NodeWidgets';
import { BioNodeActionsContext, type BioNodeActions } from '../components/canvas/bioNodeActions';
import { setSetting } from '../settings/store';
import { resetSubgraphNavAtom } from '../state/subgraphNav';
import type { NodeMetadata, ObjectInfo, WorkflowNode } from '../types';
import { partitionParams } from '../utils/paramVisibility';
import { CanvasHarness, measureCanvasInTests, type HarnessHandle } from './helpers/canvasHarness';

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

measureCanvasInTests();

const form: NodeMetadata = {
  id: 'form', display_name: 'Form', category: 'utils',
  input_types: { optional: {
    first: { type: 'STRING', default: '' },
    notes: { type: 'STRING', default: '', multiline: true },
    count: { type: 'INT', default: 3 },
    flag: { type: 'BOOLEAN', default: false },
    tint: { type: 'STRING', default: '#336699', display: 'color' },
  } },
  return_names: ['out'], return_types: ['STRING'],
};
const objectInfo: ObjectInfo = { form };
const formNode = (id: string, x: number): WorkflowNode => ({ id, type: 'form', position: [x, 0], params: {} });

// Boxes on the screen, for the elements a test places; everything else keeps jsdom's empty box.
const boxes = new Map<Element, DOMRect>();
const boundingBefore = Element.prototype.getBoundingClientRect;
beforeAll(() => {
  Element.prototype.getBoundingClientRect = function (this: Element) { return boxes.get(this) ?? boundingBefore.call(this); };
});
afterAll(() => { Element.prototype.getBoundingClientRect = boundingBefore; });
beforeEach(() => {
  getDefaultStore().set(resetSubgraphNavAtom);
  setSetting('bionodulo.viewportLocked', false);
});
afterEach(() => {
  boxes.clear();
  cleanup();
});

const nodeElement = (id: string) => document.querySelector<HTMLElement>(`.react-flow__node[data-id="${id}"]`)!;
const fieldIn = (id: string, key: string) =>
  document.querySelector<HTMLElement>(`.react-flow__node[data-id="${id}"] [data-widget="${key}"] :is(input, select, textarea)`)!;
const labelIn = (id: string, key: string) =>
  document.querySelector<HTMLElement>(`.react-flow__node[data-id="${id}"] [data-widget="${key}"] .bio-widget-label`)!;
const paramOf = (harness: HarnessHandle, id: string, key: string) => harness.nodes().find(node => node.id === id)?.params[key];

async function canvas(nodes: WorkflowNode[] = [formNode('a', 0), formNode('b', 300)]) {
  const ref = createRef<HarnessHandle>();
  render(<CanvasHarness ref={ref} nodes={nodes} objectInfo={objectInfo} />);
  await waitFor(() => { for (const node of nodes) expect(nodeElement(node.id)).toHaveStyle({ visibility: 'visible' }); });
  return ref.current!;
}

function type(field: HTMLElement, text: string) {
  act(() => field.focus());
  fireEvent.change(field, { target: { value: text } });
}

/** Lays out the canvas at (0, 0) 500 x 500 and `field` at the box given. */
function place(field: HTMLElement, box: { x: number; y: number; width: number; height: number }) {
  const host = document.querySelector('.workflow-canvas-host')!;
  const canvasBox = new DOMRect(0, 0, 500, 500);
  boxes.set(host, canvasBox);
  boxes.set(document.querySelector('.react-flow')!, canvasBox);
  boxes.set(field, new DOMRect(box.x, box.y, box.width, box.height));
}

describe('Enter in a one-line field of a node', () => {
  it('stores the value once, as one undo step, and gives the keyboard to the node', async () => {
    const harness = await canvas();
    const first = fieldIn('a', 'first');
    type(first, 'reads');
    fireEvent.keyDown(first, { key: 'Enter' });
    expect(paramOf(harness, 'a', 'first')).toBe('reads');
    expect(harness.historySteps()).toBe(1);
    expect(document.activeElement).toBe(nodeElement('a'));
    // A digit or a one-key shortcut pressed next is the canvas's, not a field's.
    const nodes = harness.nodes();
    fireEvent.keyDown(document.activeElement!, { key: '7' });
    fireEvent.keyDown(document.activeElement!, { key: '!', shiftKey: true });
    expect(harness.nodes()).toBe(nodes);
    expect(harness.historySteps()).toBe(1);
  });

  it('stores nothing when nothing was changed, and still gives the keyboard back', async () => {
    const harness = await canvas();
    const first = fieldIn('a', 'first');
    act(() => first.focus());
    fireEvent.keyDown(first, { key: 'Enter' });
    expect(harness.historySteps()).toBe(0);
    expect(paramOf(harness, 'a', 'first')).toBeUndefined();
    expect(document.activeElement).toBe(nodeElement('a'));
  });

  it('keeps text that is not a number in its field, with the reason, and stores nothing', async () => {
    const harness = await canvas();
    const count = fieldIn('a', 'count');
    type(count, 'abc');
    fireEvent.keyDown(count, { key: 'Enter' });
    expect(count).toHaveFocus();
    expect(count).toHaveAttribute('aria-invalid', 'true');
    expect(screen.getByText('Enter a number, like 1500 or 0.5')).toBeInTheDocument();
    expect(harness.historySteps()).toBe(0);
  });

  it('is a new line in a multi-line field, which keeps the keyboard', async () => {
    await canvas();
    const notes = fieldIn('a', 'notes');
    act(() => notes.focus());
    fireEvent.keyDown(notes, { key: 'Enter' });
    expect(notes).toHaveFocus();
  });
});

describe('Tab and Escape in a field of a node', () => {
  it('moves with Tab to the next field and with Shift+Tab back, storing what was typed', async () => {
    const harness = await canvas();
    const first = fieldIn('a', 'first');
    type(first, 'reads');
    fireEvent.keyDown(first, { key: 'Tab' });
    expect(fieldIn('a', 'notes')).toHaveFocus();
    expect(paramOf(harness, 'a', 'first')).toBe('reads');
    expect(harness.historySteps()).toBe(1);
    fireEvent.keyDown(fieldIn('a', 'notes'), { key: 'Tab', shiftKey: true });
    expect(first).toHaveFocus();
  });

  it('puts back with Escape what the field held and leaves it, storing nothing', async () => {
    const harness = await canvas();
    const first = fieldIn('a', 'first');
    type(first, 'typed');
    fireEvent.keyDown(first, { key: 'Escape' });
    expect(first).toHaveValue('');
    expect(first).not.toHaveFocus();
    expect(harness.historySteps()).toBe(0);
  });
});

describe('a press outside the focused field', () => {
  it('stores the edit first and still reaches what was pressed', async () => {
    const harness = await canvas();
    const first = fieldIn('a', 'first');
    type(first, 'reads');
    const header = nodeElement('b').querySelector('.bio-node-header')!;
    const seen = vi.fn((event: Event) => { expect(paramOf(harness, 'a', 'first')).toBe('reads'); return event.defaultPrevented; });
    header.addEventListener('pointerdown', seen);
    fireEvent.pointerDown(header);
    expect(first).not.toHaveFocus();
    expect(paramOf(harness, 'a', 'first')).toBe('reads');
    expect(harness.historySteps()).toBe(1);
    expect(seen).toHaveReturnedWith(false);
  });

  it('ends the edit even when whatever was pressed stops the press', async () => {
    const harness = await canvas();
    const first = fieldIn('a', 'first');
    type(first, 'reads');
    const pane = document.querySelector('.react-flow__pane')!;
    pane.addEventListener('pointerdown', event => { event.stopPropagation(); event.preventDefault(); }, true);
    fireEvent.pointerDown(pane);
    expect(first).not.toHaveFocus();
    expect(paramOf(harness, 'a', 'first')).toBe('reads');
  });

  it('leaves a press on the field itself or its label to the field', async () => {
    const harness = await canvas();
    const first = fieldIn('a', 'first');
    type(first, 'reads');
    fireEvent.pointerDown(first);
    fireEvent.pointerDown(labelIn('a', 'first'));
    expect(first).toHaveFocus();
    expect(harness.historySteps()).toBe(0);
  });

  it('lets a press on another field of the same node move the focus there itself', async () => {
    const harness = await canvas();
    const first = fieldIn('a', 'first');
    type(first, 'reads');
    const count = fieldIn('a', 'count');
    fireEvent.pointerDown(count);
    expect(first).toHaveFocus();
    act(() => count.focus());
    expect(paramOf(harness, 'a', 'first')).toBe('reads');
    expect(harness.historySteps()).toBe(1);
  });
});

describe('a field out of sight', () => {
  it('lets go of the keyboard when the view moves it out of sight, and stores the edit', async () => {
    const harness = await canvas();
    const first = fieldIn('a', 'first');
    place(first, { x: 100, y: 100, width: 120, height: 20 });
    type(first, 'reads');
    const { x, y, scale } = harness.canvas!.getViewport();
    act(() => harness.canvas!.setViewport({ x: x - 40, y, scale }));
    expect(first).toHaveFocus();
    act(() => harness.canvas!.setViewport({ x: x - 400, y, scale }));
    expect(first).not.toHaveFocus();
    expect(paramOf(harness, 'a', 'first')).toBe('reads');
    expect(harness.historySteps()).toBe(1);
  });

  it('lets go of the keyboard when the view is zoomed out to where fields are hidden', async () => {
    const harness = await canvas();
    const first = fieldIn('a', 'first');
    place(first, { x: 100, y: 100, width: 120, height: 20 });
    act(() => first.focus());
    const { x, y } = harness.canvas!.getViewport();
    act(() => harness.canvas!.setViewport({ x, y, scale: 0.3 }));
    expect(first).not.toHaveFocus();
    expect(harness.historySteps()).toBe(0);
  });

  it('does not take the focus from a press on its label, and its value does not change', async () => {
    const harness = await canvas();
    const flag = fieldIn('a', 'flag') as HTMLInputElement;
    const first = fieldIn('a', 'first');
    // Beyond the right edge of the canvas; their labels are still on it.
    place(flag, { x: 510, y: 100, width: 14, height: 14 });
    place(first, { x: 480, y: 130, width: 120, height: 20 });
    for (const [key, field] of [['flag', flag], ['first', first]] as const) {
      const label = labelIn('a', key);
      expect(fireEvent.mouseDown(label)).toBe(false);
      expect(fireEvent.click(label)).toBe(false);
      expect(field).not.toHaveFocus();
    }
    expect(flag.checked).toBe(false);
    expect(harness.historySteps()).toBe(0);
  });

  it('does not change a check box from a press on its visible part, and the press selects the node', async () => {
    const harness = await canvas();
    const flag = fieldIn('a', 'flag') as HTMLInputElement;
    // Cut by the right edge of the canvas.
    place(flag, { x: 495, y: 100, width: 14, height: 14 });
    expect(fireEvent.mouseDown(flag)).toBe(false);
    fireEvent.click(flag);
    expect(flag).not.toHaveFocus();
    expect(flag.checked).toBe(false);
    expect(paramOf(harness, 'a', 'flag')).toBeUndefined();
    expect(harness.historySteps()).toBe(0);
    await waitFor(() => expect(nodeElement('a')).toHaveClass('selected'));
  });

  it('does not open the chooser of a colour swatch from a press on its visible part', async () => {
    const harness = await canvas();
    const tint = fieldIn('a', 'tint') as HTMLInputElement;
    expect(tint.type).toBe('color');
    place(tint, { x: 480, y: 160, width: 40, height: 20 });
    expect(fireEvent.mouseDown(tint)).toBe(false);
    expect(fireEvent.click(tint)).toBe(false);
    expect(tint).not.toHaveFocus();
    expect(paramOf(harness, 'a', 'tint')).toBeUndefined();
    expect(harness.historySteps()).toBe(0);
  });

  it('still takes a press on a check box in sight', async () => {
    const harness = await canvas();
    const flag = fieldIn('a', 'flag') as HTMLInputElement;
    place(flag, { x: 100, y: 100, width: 14, height: 14 });
    expect(fireEvent.click(flag)).toBe(true);
    expect(flag.checked).toBe(true);
    expect(paramOf(harness, 'a', 'flag')).toBe(true);
    expect(harness.historySteps()).toBe(1);
  });

  it('does not take the focus from a press on its visible part', async () => {
    await canvas();
    const first = fieldIn('a', 'first');
    place(first, { x: 440, y: 100, width: 120, height: 20 });
    expect(fireEvent.mouseDown(first)).toBe(false);
  });

  it('gives back a focus that reaches it in another way', async () => {
    await canvas();
    const first = fieldIn('a', 'first');
    place(first, { x: 100, y: 600, width: 120, height: 20 });
    act(() => first.focus());
    expect(first).not.toHaveFocus();
  });

  it('is brought into sight when Tab goes to it', async () => {
    const harness = await canvas();
    const first = fieldIn('a', 'first');
    const notes = fieldIn('a', 'notes');
    place(first, { x: 100, y: 440, width: 120, height: 20 });
    place(notes, { x: 100, y: 470, width: 120, height: 60 });
    act(() => first.focus());
    const before = harness.canvas!.getViewport();
    fireEvent.keyDown(first, { key: 'Tab' });
    expect(notes).toHaveFocus();
    // The field's bottom 12 px above the canvas's bottom edge.
    expect(harness.canvas!.getViewport()).toEqual({ ...before, y: before.y - 42 });
  });

  it('ends the edit instead when Tab goes to it and the view is locked', async () => {
    const harness = await canvas();
    const first = fieldIn('a', 'first');
    const notes = fieldIn('a', 'notes');
    place(first, { x: 100, y: 440, width: 120, height: 20 });
    place(notes, { x: 100, y: 470, width: 120, height: 60 });
    act(() => setSetting('bionodulo.viewportLocked', true));
    type(first, 'reads');
    const before = harness.canvas!.getViewport();
    fireEvent.keyDown(first, { key: 'Tab' });
    expect(notes).not.toHaveFocus();
    expect(first).not.toHaveFocus();
    expect(harness.canvas!.getViewport()).toEqual(before);
    expect(paramOf(harness, 'a', 'first')).toBe('reads');
  });
});

describe('a field that leaves the page while it has the keyboard', () => {
  it('drops what was typed, and the keyboard goes to the page, not to another field', () => {
    const setParam = vi.fn();
    const actions = { setParam, setParamsExpanded: vi.fn() } as unknown as BioNodeActions;
    const widgets = (linked: string[]) => (
      <ReactFlowProvider><BioNodeActionsContext.Provider value={actions}>
        <NodeWidgets nodeId="n" meta={form} params={{}} linked={linked} layers={partitionParams(form, {}, linked, 'all')} expanded={undefined} />
      </BioNodeActionsContext.Provider></ReactFlowProvider>
    );
    const view = render(widgets([]));
    const first = screen.getByLabelText('First');
    type(first, 'reads');
    // A browser blurs a focused field as it is removed; jsdom does not, and
    // React 19 does not hand that blur to the field either. The field's own
    // blur handler is called here as the field is removed, so what this tests
    // is that the field commits nothing then, whoever delivers the blur.
    const propsKey = Object.keys(first).find(key => key.startsWith('__reactProps$'))!;
    const { onBlur } = (first as unknown as Record<string, { onBlur: (event: unknown) => void }>)[propsKey];
    const removeChild = Node.prototype.removeChild;
    const removing = vi.spyOn(Node.prototype, 'removeChild').mockImplementation(function (this: Node, child) {
      if (child.contains(first)) onBlur({ target: first, currentTarget: first, relatedTarget: null });
      return removeChild.call(this, child) as typeof child;
    });
    // Someone else links the parameter: its field gives way to "linked".
    view.rerender(widgets(['first']));
    removing.mockRestore();
    expect(screen.queryByLabelText('First')).toBeNull();
    expect(document.activeElement).toBe(document.body);
    expect(setParam).not.toHaveBeenCalled();
  });
});
