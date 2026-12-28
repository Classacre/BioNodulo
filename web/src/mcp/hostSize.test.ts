import type { McpUiHostContext } from '@modelcontextprotocol/ext-apps';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createHeightRequest, heightFor } from './hostSize';

const asked = (height: number, fixed = false) => ({ height, fixed });

describe('the height for a chat', () => {
  it('is the usual one when the chat names no limit', () => {
    expect(heightFor(undefined)).toEqual(asked(640));
    expect(heightFor({})).toEqual(asked(640));
    expect(heightFor({ displayMode: 'inline', containerDimensions: { maxWidth: 700 } })).toEqual(asked(640));
  });
  it('keeps to a smaller limit and does not grow with a larger one', () => {
    expect(heightFor({ containerDimensions: { maxHeight: 480.6 } })).toEqual(asked(480));
    expect(heightFor({ containerDimensions: { maxHeight: 5000 } })).toEqual(asked(640));
  });
  it('is the height the chat fixes', () => {
    expect(heightFor({ containerDimensions: { height: 300, width: 700 } })).toEqual(asked(300, true));
    expect(heightFor({ containerDimensions: { height: 900 } })).toEqual(asked(900, true));
  });
  it('does not take a height that is none', () => {
    for (const value of [0, -5, Number.NaN, Infinity, '500', null]) {
      expect(heightFor({ containerDimensions: { maxHeight: value } } as unknown as McpUiHostContext)).toEqual(asked(640));
      expect(heightFor({ containerDimensions: { height: value } } as unknown as McpUiHostContext)).toEqual(asked(640));
    }
  });
  it('is left to the chat in full size and in picture in picture', () => {
    expect(heightFor({ displayMode: 'fullscreen', containerDimensions: { maxHeight: 500 } })).toBeUndefined();
    expect(heightFor({ displayMode: 'pip' })).toBeUndefined();
  });
});

describe('asking the chat for it', () => {
  const pageHeight = () => document.documentElement.style.getPropertyValue('--chat-height');
  let context: McpUiHostContext | undefined;
  let answer: (size: { width?: number; height?: number }) => void;
  const sizes: (number | undefined)[] = [];
  const open = (opening?: McpUiHostContext) => {
    context = opening;
    const request = createHeightRequest({
      getHostContext: () => context,
      sendSizeChanged: async size => { sizes.push(size.height); answer(size); },
    });
    request();
    return (change: McpUiHostContext) => {
      context = { ...context, ...change };
      request();
    };
  };

  beforeEach(() => {
    sizes.length = 0;
    answer = () => {};
    vi.stubGlobal('innerHeight', 150);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    document.documentElement.style.removeProperty('--chat-height');
  });

  it('asks once at the opening and gives the page the same height', () => {
    const change = open();
    expect(sizes).toEqual([640]);
    expect(pageHeight()).toBe('640px');
    change({ theme: 'dark' });
    expect(sizes).toEqual([640]);
  });
  it('asks again when the limit changes', () => {
    const change = open({ containerDimensions: { maxHeight: 480 } });
    change({ containerDimensions: { maxHeight: 900 } });
    change({ containerDimensions: { maxHeight: 300 } });
    expect(sizes).toEqual([480, 640, 300]);
    expect(pageHeight()).toBe('300px');
  });
  it('says a fixed height once and leaves the page to fill it', () => {
    const change = open({ containerDimensions: { height: 300 } });
    change({ containerDimensions: { height: 320 } });
    expect(sizes).toEqual([300]);
    expect(pageHeight()).toBe('');
  });
  it('asks for nothing in full size and anew on the way back', () => {
    const change = open();
    change({ displayMode: 'fullscreen' });
    expect(sizes).toEqual([640]);
    expect(pageHeight()).toBe('');
    // The window in full size happens to have the height the frame should get.
    vi.stubGlobal('innerHeight', 640);
    change({ displayMode: 'inline' });
    expect(sizes).toEqual([640, 640]);
    expect(pageHeight()).toBe('640px');
  });
  // A chat may name only the display mode on the way back; the height it named before then still stands.
  it('says a height the chat fixed again on the way back from full size', () => {
    const change = open();
    change({ containerDimensions: { height: 640 } });
    change({ displayMode: 'fullscreen' });
    change({ displayMode: 'inline' });
    expect(sizes).toEqual([640, 640]);
  });
  it('says the height that came with full size on the way back', () => {
    const change = open();
    change({ displayMode: 'fullscreen', containerDimensions: { height: 900 } });
    change({ displayMode: 'inline' });
    expect(sizes).toEqual([640, 900]);
  });
  it.each([
    ['a fixed height that is always a little more', (size: number): { height?: number; maxHeight?: number } => ({ height: size + 2 })],
    ['a limit that is always a little less', (size: number): { height?: number; maxHeight?: number } => ({ maxHeight: size - 2 })],
  ])('is not drawn into a loop by a chat that answers with %s', (_, dimensions) => {
    const changes: (() => void)[] = [];
    answer = size => changes.push(() => {
      const next = dimensions(size.height!);
      vi.stubGlobal('innerHeight', next.height ?? next.maxHeight);
      change({ containerDimensions: next } as McpUiHostContext);
    });
    const change = open();
    for (let i = 0; i < 20; i += 1) changes[i]?.();
    expect(sizes).toEqual([640]);
  });
});
