import { describe, expect, it } from 'vitest';
import { followReroutes } from '../components/canvas/model/toGraphNode';
import { edgeLookCache, toRfEdge } from '../components/canvas/model/rfElements';
import { BUILT_IN_PALETTES, completePalette } from '../state/palettes';
import {
  ALL_TYPE_COLORS, DARK_TEXT_ON_COLOR, NEUTRAL_TYPE_COLOR, PORT_RING_CONTRAST, contrastRatio, portColorVars, portRingColor, textColorOn, typeColor,
} from '../utils/typeColors';
import type { WorkflowEdge } from '../types';

describe('type colours', () => {
  it('gives a known type its colour, whatever its case', () => {
    expect(typeColor('FASTQ')).toBe('#f59e0b');
    expect(typeColor('fastq')).toBe('#f59e0b');
    expect(typeColor('BAM')).toBe('#3b82f6');
  });

  it('gives any other type a colour from its name, the same every time', () => {
    const first = typeColor('SPECTRA_MZML');
    expect(first).toMatch(/^#[0-9a-f]{6}$/);
    expect(typeColor('SPECTRA_MZML')).toBe(first);
    expect(typeColor('spectra_mzml')).toBe(first);
  });

  it('colours a union by its first member', () => {
    expect(typeColor('BAM,SAM')).toBe(typeColor('BAM'));
    expect(typeColor('VCF|BCF')).toBe(typeColor('VCF'));
    expect(typeColor(' fasta , FASTQ')).toBe(typeColor('FASTA'));
  });

  it('draws ANY, * and an untyped port in neutral grey', () => {
    for (const type of ['ANY', 'any', '*', '', undefined, null]) expect(typeColor(type)).toBe(NEUTRAL_TYPE_COLOR);
    expect(typeColor('*,BAM')).toBe(NEUTRAL_TYPE_COLOR);
  });

  it('colours a link like the port it leaves', () => {
    const edge: WorkflowEdge = { id: 'e', from: { node: 'a', output: 'reads' }, to: { node: 'b', input: 'reads' } };
    const rfEdge = toRfEdge(edge, {
      outType: 'FASTQ_PAIRED', look: edgeLookCache(2, false), pathType: 'bezier', animated: false, selected: false, boundary: false, muted: false,
    });
    expect(rfEdge.style).toMatchObject({ stroke: typeColor('FASTQ_PAIRED'), '--xy-edge-stroke-width': 2 });
  });

  it('picks the text colour that reads on a type colour', () => {
    expect(textColorOn('#f59e0b')).toBe(DARK_TEXT_ON_COLOR);
    expect(textColorOn('#334155')).toBe('#ffffff');
    expect(textColorOn('not a colour')).toBe('#ffffff');
  });
});

describe('the ring of a free port', () => {
  it('stands out 3:1 from the node and the canvas around it in every built-in palette, for every type colour', () => {
    expect(BUILT_IN_PALETTES).toHaveLength(6);
    const misses: string[] = [];
    for (const palette of BUILT_IN_PALETTES) {
      const mode = palette.mode ?? 'light';
      const tokens = completePalette(palette)[mode];
      for (const color of ALL_TYPE_COLORS) {
        const ring = portRingColor(color, mode);
        for (const background of [tokens.surface, tokens.canvas]) {
          const ratio = contrastRatio(ring, background);
          if (ratio < PORT_RING_CONTRAST) misses.push(`${palette.id} ${color} -> ${ring} on ${background}: ${ratio.toFixed(2)}`);
        }
      }
    }
    expect(misses).toEqual([]);
  });

  it('keeps a type colour that already stands out, and changes a faint one only as far as it must', () => {
    // Indigo is dark enough on light palettes and light enough on dark ones.
    expect(portRingColor(typeColor('INT'), 'light')).toBe(typeColor('INT'));
    // Lime is 1.5:1 on white: darkened, but not to the 4.5:1 of text.
    const lime = portRingColor('#a3e635', 'light');
    expect(lime).not.toBe('#a3e635');
    expect(contrastRatio(lime, '#eef3f4')).toBeGreaterThanOrEqual(3);
    expect(contrastRatio(lime, '#eef3f4')).toBeLessThan(4);
    // Dark blue is lightened for the dark palettes.
    expect(contrastRatio(portRingColor(typeColor('CRAM'), 'dark'), '#1e293b')).toBeGreaterThanOrEqual(3);
  });

  it('is handed to each port with its type colour', () => {
    expect(portColorVars('FASTQ')).toEqual({
      '--port-color': typeColor('FASTQ'),
      '--port-ring-light': portRingColor(typeColor('FASTQ'), 'light'),
      '--port-ring-dark': portRingColor(typeColor('FASTQ'), 'dark'),
    });
  });

  it('measures contrast as WCAG does', () => {
    expect(contrastRatio('#000000', '#ffffff')).toBeCloseTo(21, 5);
    expect(contrastRatio('#777777', '#ffffff')).toBeCloseTo(4.48, 2);
  });
});

describe('a link through a reroute', () => {
  const link = (id: string, from: string, output: string, to: string, input: string): WorkflowEdge => ({
    id, from: { node: from, output }, to: { node: to, input },
  });

  it('keeps the type of what feeds the reroute, along a chain of reroutes', () => {
    const outTypes = new Map([['reads:out', 'FASTQ'], ['r1:output', 'ANY'], ['r2:output', 'ANY'], ['r3:output', 'ANY']]);
    // Listed against the flow, so one pass is not enough.
    const edges = [link('c', 'r2', 'output', 'r3', 'input'), link('b', 'r1', 'output', 'r2', 'input'), link('a', 'reads', 'out', 'r1', 'input')];

    followReroutes(outTypes, edges, new Set(['r1', 'r2', 'r3']));

    expect([outTypes.get('r1:output'), outTypes.get('r2:output'), outTypes.get('r3:output')]).toEqual(['FASTQ', 'FASTQ', 'FASTQ']);
  });

  it('leaves a reroute nothing feeds, or one whose ports are not known yet, as it was', () => {
    const outTypes = new Map([['reads:out', 'FASTQ'], ['r1:output', 'ANY']]);

    followReroutes(outTypes, [link('a', 'reads', 'out', 'r2', 'input')], new Set(['r1', 'r2']));

    expect(outTypes.get('r1:output')).toBe('ANY');
    expect(outTypes.has('r2:output')).toBe(false);
  });

  it('ends on a loop of reroutes', () => {
    const outTypes = new Map([['r1:output', 'ANY'], ['r2:output', 'BAM']]);

    followReroutes(outTypes, [link('a', 'r1', 'output', 'r2', 'input'), link('b', 'r2', 'output', 'r1', 'input')], new Set(['r1', 'r2']));

    expect(outTypes.get('r1:output')).toMatch(/^(ANY|BAM)$/);
  });
});
