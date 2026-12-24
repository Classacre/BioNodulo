// What the selection toolbar keeps clear of, read from a page: placeToolbar
// gathers the nodes, the frames and their titles, and moves the toolbar. The
// rule that chooses among the places is tested in selectionToolbarPlacement.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { placeToolbar } from '../components/canvas/toolbarPlacement';

type Box = [left: number, top: number, right: number, bottom: number];

/** An element that is laid out at `box`; jsdom lays nothing out. */
function laidOut(className: string, [left, top, right, bottom]: Box): HTMLElement {
  const element = document.createElement('div');
  element.className = className;
  element.getBoundingClientRect = () => new DOMRect(left, top, right - left, bottom - top);
  return element;
}
function node(id: string, box: Box, frame = false): HTMLElement {
  const element = laidOut(`react-flow__node${frame ? ' react-flow__node-group' : ''}`, box);
  element.dataset.id = id;
  return element;
}
const title = (box: Box) => laidOut('bio-group-node-label', box);

/** A canvas of 1000 x 800 with node a selected and the toolbar 8 px above it, and `others`: where the toolbar goes. */
function placed(...others: HTMLElement[]): string {
  const host = laidOut('workflow-canvas-host', [0, 0, 1000, 800]);
  const toolbar = laidOut('bio-node-toolbar', [400, 260, 600, 292]);
  host.append(node('a', [400, 300, 600, 400]), ...others, toolbar);
  document.body.append(host);
  placeToolbar(toolbar, ['a']);
  expect(toolbar.style.visibility).toBe('');
  return toolbar.style.translate;
}

const ABOVE = '';
const BELOW = '0px 148px';
const AROUND: Box = [370, 240, 630, 430];

beforeEach(() => {
  // jsdom has no CSS object.
  vi.stubGlobal('CSS', { escape: (value: string) => value });
});
afterEach(() => {
  document.body.replaceChildren();
  vi.unstubAllGlobals();
});

describe('the selection toolbar', () => {
  it('stays above a node with nothing around it', () => {
    expect(placed()).toBe(ABOVE);
  });

  it('stays above, over the frame that holds the selection', () => {
    expect(placed(node('g', AROUND, true))).toBe(ABOVE);
  });

  it('goes below when it would lie on another node', () => {
    expect(placed(node('b', [400, 200, 600, 280]))).toBe(BELOW);
  });

  it('counts a frame beside the selection by its header, not by its empty body', () => {
    expect(placed(node('g', [500, 100, 900, 350], true))).toBe(ABOVE);
    document.body.replaceChildren();
    expect(placed(node('g', [450, 250, 900, 500], true))).toBe(BELOW);
  });

  it('keeps off the title of a frame', () => {
    expect(placed(title([420, 262, 520, 280]))).toBe(BELOW);
  });

  it('covers the title of the frame that holds the selection rather than a node below', () => {
    expect(placed(node('g', AROUND, true), title([380, 262, 480, 280]), node('b', [400, 408, 600, 500]))).toBe(ABOVE);
  });
});
