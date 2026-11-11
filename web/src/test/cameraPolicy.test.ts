import { describe, expect, it } from 'vitest';
import { DEFAULT_VIEWPORT, FIT_ALL, FIT_NODE, shouldFitOnOpen } from '../utils/cameraPolicy';

describe('camera policy', () => {
  it('never lets an automatic fit magnify past 100 %', () => {
    expect(FIT_ALL.maxZoom).toBe(1);
    expect(FIT_NODE.maxZoom).toBe(1);
  });

  it('opens an empty workflow at the origin at 100 %', () => {
    expect(DEFAULT_VIEWPORT).toEqual({ x: 0, y: 0, zoom: 1 });
  });

  it('fits only a workflow that has nodes', () => {
    expect(shouldFitOnOpen(0)).toBe(false);
    expect(shouldFitOnOpen(1)).toBe(true);
    expect(shouldFitOnOpen(40)).toBe(true);
  });
});
