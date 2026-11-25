import { describe, expect, it, vi } from 'vitest';
import { createRemoteFillFit } from '../utils/cameraPolicy';

describe('createRemoteFillFit', () => {
  it('fits on the first remote nodes into an empty tab, then never again', () => {
    const fit = vi.fn();
    const report = createRemoteFillFit(true, fit);
    report(0, 0);
    expect(fit).not.toHaveBeenCalled();
    report(0, 3);
    report(0, 5);
    expect(fit).toHaveBeenCalledTimes(1);
  });

  it('stays still once the tab has nodes of its own, or when it opened with some', () => {
    const fit = vi.fn();
    const filled = createRemoteFillFit(true, fit);
    filled(1, 2);
    filled(0, 2);
    createRemoteFillFit(false, fit)(0, 2);
    expect(fit).not.toHaveBeenCalled();
  });
});
