// What an exported picture must let a person read whatever its size: the title
// of every node, whole and on its header, and which of two ports with nearly
// the same name is which.
import { beforeEach, describe, expect, it } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import { setLanguage } from '../i18n';
import type { NodeMetadata, Workflow, WorkflowNode } from '../types';
import { exportPicture, workflowPicture } from '../utils/workflowPicture';

const catalogue = normalizeObjectInfo(rawMetadata);
const templates = Object.entries(import.meta.glob<Workflow>('../../../templates/*.json', { eager: true, import: 'default' }))
  .map(([path, workflow]) => [path.split('/').at(-1)!.replace(/\.json$/, ''), workflow] as const);

const wf = (nodes: WorkflowNode[]) => (
  { id: 'wf', version: '2.0', app: 'bionodulo', name: 'Read me', nodes, edges: [] }) as unknown as Workflow;
const node = (id: string, type: string, x = 0, y = 0, extra: Partial<WorkflowNode> = {}): WorkflowNode => (
  { id, type, position: [x, y], params: {}, ...extra });
const parse = (url: string) => new DOMParser().parseFromString(decodeURIComponent(url.slice(url.indexOf(',') + 1)), 'image/svg+xml');
const num = (element: Element, name: string) => Number(element.getAttribute(name));

beforeEach(async () => { await setLanguage('en'); });

describe('the title of a node in an exported picture', () => {
  /** Where each node's header, body and title end, from the top of the picture. A descender reaches 0.2 of the size below the baseline. */
  function nodesOf(svg: string) {
    return [...parse(svg).querySelectorAll('path:not([fill="none"])')].map(header => {
      const d = header.getAttribute('d')!;
      const numbers = [...d.matchAll(/-?\d+(?:\.\d+)?/g)].map(match => Number(match[0]));
      const down = Number(/ v(-?[\d.]+)/.exec(d)![1]);
      // M x,y q 0,-r r,-r h w q r,0 r,r v down: the first y, up by the radius and down again.
      const headerBottom = numbers[1] + down;
      let title = header.nextElementSibling!;
      while (title.tagName !== 'text') title = title.nextElementSibling!;
      const body = header.previousElementSibling!;
      return {
        headerBottom, titleBottom: num(title, 'y') + 0.2 * num(title, 'font-size'),
        bodyTop: num(body, 'y'), bodyBottom: num(body, 'y') + num(body, 'height'),
      };
    });
  }
  const apart = (extra: Partial<WorkflowNode> = {}) => wf([node('a', 'fastqc'), node('b', 'fastqc', 9000, 9000, extra)]);

  it.each([['open', {}], ['collapsed', { ui: { collapsed: true } }]])('stands whole on its header however small the nodes are drawn: %s', (_, extra) => {
    const picture = exportPicture(apart(extra), { objectInfo: catalogue });
    const nodes = nodesOf(picture.svg);
    expect(nodes).toHaveLength(2);
    for (const { headerBottom, titleBottom, bodyBottom } of nodes) {
      expect(headerBottom).toBeGreaterThanOrEqual(titleBottom);
      expect(bodyBottom).toBeGreaterThanOrEqual(headerBottom - 0.11);
      expect(bodyBottom).toBeLessThanOrEqual(picture.height);
    }
  });

  it('of a note at the lower edge ends inside the picture', () => {
    const picture = exportPicture(wf([node('a', 'fastqc'), node('n', 'note', 9000, 9000, { ui: { title: 'Pay', collapsed: true } })]), { objectInfo: catalogue });
    const title = [...parse(picture.svg).querySelectorAll('text')].at(-1)!;
    expect(title.textContent).toBe('Pay');
    expect(num(title, 'y') + 0.2 * num(title, 'font-size')).toBeLessThanOrEqual(picture.height);
  });

  it.each(templates)('is whole on every node of %s', (_, workflow) => {
    const picture = exportPicture(workflow, { objectInfo: catalogue });
    for (const { headerBottom, titleBottom } of nodesOf(picture.svg)) {
      expect(headerBottom).toBeGreaterThanOrEqual(titleBottom);
      expect(titleBottom).toBeLessThanOrEqual(picture.height);
    }
  });

  it('changes nothing in a picture whose headers are as tall as their titles', () => {
    const near = wf([node('a', 'fastqc'), node('b', 'multiqc', 300)]);
    const { svg, width, height } = exportPicture(near, { objectInfo: catalogue });
    expect(svg).toBe(workflowPicture(near, { objectInfo: catalogue, width, height }));
  });
});

describe('port names that share a long start', () => {
  /** The names drawn on a node with these inputs; its two long outputs leave them half the row. */
  const inputs = (...labels: string[]) => inputsAt(undefined, ...labels);
  function inputsAt(width: number | undefined, ...labels: string[]): string[] {
    const meta = {
      id: 'ports', display_name: 'Ports', category: 'utility',
      input_types: { required: Object.fromEntries(labels.map((label, i) => [`in${i}`, { type: 'FASTQ', label }])) },
      return_types: ['FASTQ', 'FASTQ'], return_names: ['summary_of_all_reads_kept_TXT', 'summary_of_all_reads_kept_TSV'],
    } as unknown as NodeMetadata;
    const svg = parse(workflowPicture(wf([node('a', 'ports', 0, 0, { ui: { width } })]), { objectInfo: { ports: meta } }));
    return [...svg.querySelectorAll('g.node-rows text:not([text-anchor])')].map(text => text.textContent!);
  }

  it.each([
    [['Transposed report TXT', 'Transposed report TSV'], ['…TXT', '…TSV']],
    [['Reference gene sets', 'Reference gene sets cached'], ['…sets', '…cached']],
    // The last word is the same: as many as tell them apart.
    [['Adapter for read 1 file', 'Adapter for read 2 file'], ['…1 file', '…2 file']],
  ])('keep the end that tells them apart: %s', (labels, ends) => {
    const drawn = inputs(...labels);
    drawn.forEach((name, i) => {
      expect(name.endsWith(ends[i]), name).toBe(true);
      const start = name.slice(0, -ends[i].length);
      expect(start).not.toBe('');
      expect(labels[i].startsWith(start)).toBe(true);
    });
    expect(new Set(drawn).size).toBe(drawn.length);
  });

  it('keep it at every width of the node, also where only the last characters do not fit', () => {
    const labels = ['Transposed report TXT', 'Transposed report TSV'];
    for (let width = 180; width <= 360; width += 1) {
      const drawn = inputsAt(width, ...labels);
      expect(drawn[0].endsWith('TXT') && drawn[1].endsWith('TSV'), `${width}: ${drawn}`).toBe(true);
    }
  });

  it('keep an end no other name of the node reads like, also among names in pairs', () => {
    const labels = ['Reads of lane 1 kept', 'Reads of lane 1 lost', 'Reads of lane 2 kept', 'Reads of lane 2 lost'];
    const drawn = inputs(...labels);
    expect(new Set(drawn).size).toBe(4);
    // The last two rows have no output beside them, and the room for the whole name.
    expect(drawn.slice(2)).toEqual(labels.slice(2));
    drawn.slice(0, 2).forEach((name, i) => {
      const [start, end] = name.split('…');
      expect(labels.filter(label => label.startsWith(start) && label.endsWith(end))).toEqual([labels[i]]);
    });
  });

  it('are cut at the end when they are one and the same, differ early or differ in one long word', () => {
    for (const labels of [
      ['Transposed report table', 'Transposed report table'],
      ['Forward reads of the sample', 'Reverse reads of the sample'],
      ['Transposedreportintabletxt', 'Transposedreportintabletsv'],
    ]) {
      inputs(...labels).forEach((name, i) => {
        expect(name.endsWith('…'), name).toBe(true);
        expect(labels[i].startsWith(name.slice(0, -1))).toBe(true);
      });
    }
  });
});
