import { act, cleanup, render } from '@testing-library/react';
import { useRef } from 'react';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { usePortColumns } from '../components/canvas/portLabels';
import { setSetting } from '../settings/store';

function Ports({ inputs, outputs }: { inputs: string[]; outputs: string[] }) {
  const ref = useRef<HTMLDivElement>(null);
  usePortColumns(ref, inputs, outputs, 220);
  return (
    <div ref={ref} className="bio-node-io" data-testid="io">
      {[...inputs, ...outputs].map(label => <span key={label} className="bio-node-port-label">{label}</span>)}
    </div>
  );
}

// jsdom has no canvas to measure text with: each character is 6 px wide. The
// module keeps the first context it gets, so every test shares this one.
const measureText = vi.fn((text: string) => ({ width: text.length * 6 }));

beforeAll(() => {
  vi.stubGlobal('OffscreenCanvas', class {
    getContext() { return { font: '', measureText }; }
  });
});
afterAll(() => vi.unstubAllGlobals());
afterEach(() => {
  cleanup();
  act(() => setSetting('bionodulo.canvas.nodeFontSize', 12));
});

describe('the port columns of a node', () => {
  it('go back to the stylesheet when the node loses its last port label', () => {
    const view = render(<Ports inputs={['Reads']} outputs={['Report']} />);
    const io = view.getByTestId('io');
    Object.defineProperty(io, 'clientWidth', { configurable: true, value: 220 });
    view.rerender(<Ports inputs={['Reads', 'Adapters']} outputs={['Report']} />);
    expect(io.style.gridTemplateColumns).not.toBe('');

    view.rerender(<Ports inputs={[]} outputs={[]} />);
    expect(io.style.gridTemplateColumns).toBe('');
  });

  it('are measured again when the node text size changes', () => {
    render(<Ports inputs={['Reads']} outputs={['Report']} />);
    const before = measureText.mock.calls.length;
    act(() => setSetting('bionodulo.canvas.nodeFontSize', 14));
    expect(measureText.mock.calls.length).toBeGreaterThan(before);
  });
});
