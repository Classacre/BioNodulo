import { describe, expect, it } from 'vitest';
import { followReroutes } from '../components/canvas/model/toGraphNode';
import { edgeLookCache, toRfEdge } from '../components/canvas/model/rfElements';
import { DARK_TEXT_ON_COLOR, NEUTRAL_TYPE_COLOR, textColorOn, typeColor } from '../utils/typeColors';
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
