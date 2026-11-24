import { describe, expect, it } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import type { NodeMetadata, ObjectInfo, Workflow, WorkflowNode } from '../types';
import { GROUP_DEFAULT_COLOR, nodeColor } from '../utils/nodeColor';
import { findNodeCategory } from '../utils/nodeCategories';
import { NODE_FIELD_ROW_H, NODE_NOTE_WIDTH, NODE_WIDTH } from '../utils/nodeLayout';
import { DARK_TEXT_ON_COLOR, frameTitleColor, textColorOn } from '../utils/typeColors';
import { renderWorkflowThumbnail } from '../utils/workflowThumbnail';

function svgOf(nodes: WorkflowNode[], objectInfo?: ObjectInfo): string {
  const workflow = { id: 'wf', version: '2.0', app: 'bionodulo', name: 'Thumb', nodes, edges: [] } as unknown as Workflow;
  const url = renderWorkflowThumbnail(workflow, { objectInfo });
  return decodeURIComponent(url.slice(url.indexOf(',') + 1));
}

// One node fills the default 640 x 400 thumbnail with a 24 px margin, so
// its drawn height gives back the height it was given.
function heightOf(node: WorkflowNode, objectInfo?: ObjectInfo): number {
  const svg = svgOf([node], objectInfo);
  const drawn = Number(/<rect x="[\d.]+" y="[\d.]+" width="[\d.]+" height="([\d.]+)"/.exec(svg.slice(svg.indexOf('<rect', 10)))![1]);
  // drawn = h * min(640 / (NODE_WIDTH + 48), 400 / (h + 48)): the width
  // decides the scale unless the node is too tall for that.
  const byWidth = drawn / (640 / (NODE_WIDTH + 48));
  return Math.round(400 / (byWidth + 48) >= 640 / (NODE_WIDTH + 48) ? byWidth : (48 * drawn) / (400 - drawn));
}

// A thumbnail stands for the canvas, so a node keeps the colour it has there.
describe('workflow thumbnail colours', () => {
  it('draws a node in its canvas colour when only the type is known', () => {
    const svg = svgOf([{ id: 'qc', type: 'fastqc', position: [0, 0], params: {} }]);

    expect(nodeColor({ id: 'fastqc' })).toBe('#ec4899');
    expect(svg).toContain('stroke="#ec4899"');
  });

  it('uses the category of the node metadata saved with the workflow', () => {
    const nodeInfo = { id: 'my_mapper', display_name: 'My mapper', category: 'Alignment' } as NodeMetadata;
    const svg = svgOf([{ id: 'map', type: 'my_mapper', position: [0, 0], params: {}, node_info: nodeInfo }]);

    expect(svg).toContain(`stroke="${findNodeCategory('Alignment')!.color}"`);
  });

  it('keeps a colour the user picked', () => {
    const svg = svgOf([{ id: 'qc', type: 'fastqc', position: [0, 0], params: {}, ui: { color: '#123456' } }]);

    expect(svg).toContain('stroke="#123456"');
    expect(svg).not.toContain('#ec4899');
  });

  it('writes a title dark on a light header and white on a dark one, as the canvas does', () => {
    const titleFill = (color: string) => /<text [^>]*fill="([^"]+)">fastp<\/text>/
      .exec(svgOf([{ id: 't', type: 'fastp', position: [0, 0], params: {}, ui: { color, title: 'fastp' } }]))?.[1];
    expect(titleFill('#f59e0b')).toBe(DARK_TEXT_ON_COLOR);
    expect(titleFill('#475569')).toBe('#ffffff');
  });

  it('draws a node whose stored colour cannot be read in its category colour, as the canvas does', () => {
    const svg = svgOf([{ id: 'qc', type: 'fastqc', position: [0, 0], params: {}, ui: { color: 'var(--nope)', title: 'QC' } }]);
    expect(svg).toContain('stroke="#ec4899"');
    expect(svg).not.toContain('var(--nope)');
    expect(svg).toContain(`fill="${textColorOn('#ec4899')}">QC</text>`);
  });

  it('guesses a node without catalogue entry from its stored values, a row each', () => {
    const tall = heightOf({ id: 'x', type: 'unknown_tool', position: [0, 0], params: { a: 1, b: 'two', c: true } });
    const short = heightOf({ id: 'y', type: 'unknown_tool', position: [0, 0], params: { a: 1 } });
    expect(tall - short).toBe(2 * NODE_FIELD_ROW_H);
  });
});

describe('workflow thumbnails drawn with the node catalogue', () => {
  const catalogue = normalizeObjectInfo(rawMetadata);

  it('colours a node by its catalogue category, as the canvas does, when the workflow carries no node metadata', () => {
    const svg = svgOf([{ id: 'q', type: 'fastqc', position: [0, 0], params: {} }],
      { fastqc: { id: 'fastqc', display_name: 'FastQC', category: 'Alignment' } });
    expect(svg).toContain(`stroke="${findNodeCategory('Alignment')!.color}"`);
    expect(svg).not.toContain('stroke="#ec4899"');
  });

  it('sizes a node as the canvas draws it at 100 %', () => {
    // Measured in the editor: an Integer is 92 px, fastp 256, String Operations with "14 more" 210.
    expect(heightOf({ id: 'n', type: 'integer_primitive', position: [0, 0], params: { value: 3 } }, catalogue)).toBe(92);
    expect(heightOf({ id: 't', type: 'fastp', position: [0, 0], params: {} }, catalogue)).toBe(256);
    expect(heightOf({ id: 'o', type: 'string_operations', position: [0, 0], params: { operation: 'concat' } }, catalogue)).toBe(210);
    expect(heightOf({ id: 's', type: 'string_primitive', position: [0, 0], params: { value: 'a\nb\nc' } }, catalogue)).toBe(154);
  });
});

describe('workflow thumbnails of notes and frames', () => {
  const rects = (svg: string) => [...svg.matchAll(/<rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)"[^>]*\/>/g)]
    .map(match => ({ tag: match[0], x: Number(match[1]), y: Number(match[2]), w: Number(match[3]), h: Number(match[4]) }));

  it('draws a note as wide as the canvas does', () => {
    const svg = svgOf([
      { id: 'n', type: 'note', position: [0, 0], params: { text: 'Read me' } },
      { id: 't', type: 'unknown_tool', position: [400, 0], params: {} },
    ]);
    const [note, tool] = rects(svg);
    expect(note.w / tool.w).toBeCloseTo(NODE_NOTE_WIDTH / NODE_WIDTH, 2);
  });

  it('draws a frame as a tinted box with its title behind the nodes it holds, not as a node', () => {
    const svg = svgOf([
      { id: 'f', type: 'group', position: [-40, -60], params: {}, ui: { title: 'Phase one', color: '#10b981', width: 600, height: 300 } },
      { id: 't', type: 'unknown_tool', position: [0, 0], params: {}, parentId: 'f' },
    ]);
    const [frame, tool] = rects(svg);
    expect(frame.tag).toContain('fill="#10b981" fill-opacity="0.08"');
    expect(frame.w / frame.h).toBeCloseTo(2, 2);
    expect(frame.w / tool.w).toBeCloseTo(600 / NODE_WIDTH, 2);
    expect(svg.indexOf(frame.tag)).toBeLessThan(svg.indexOf(tool.tag));
    // The title is the frame's colour made readable on its tinted body, as on the canvas.
    expect(svg).toContain(`fill="${frameTitleColor('#10b981', 'dark')}">Phase one</text>`);
    expect(svg).not.toContain('>group</text>');
  });

  it('draws a frame whose stored colour cannot be read in the default frame colour', () => {
    const svg = svgOf([
      { id: 'f', type: 'group', position: [0, 0], params: {}, ui: { title: 'Odd', color: 'not a colour', width: 400, height: 200 } },
    ]);
    expect(svg).toContain(`fill="${GROUP_DEFAULT_COLOR}" fill-opacity="0.08"`);
    expect(svg).toContain(`fill="${frameTitleColor(GROUP_DEFAULT_COLOR, 'dark')}">Odd</text>`);
    expect(svg).not.toContain('not a colour');
  });
});
