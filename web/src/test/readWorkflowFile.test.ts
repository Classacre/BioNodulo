import { describe, expect, it } from 'vitest';
import {
  asWorkflow, importFormatOf, isPngFile, readText, workflowInPng,
} from '../features/workflow/readWorkflowFile';
import { pngFile, plainPng, workflowNamed } from './helpers/workflowFiles';

/** Text as Windows programs save "Unicode": UTF-16, little endian, behind a byte order mark. */
function utf16(text: string): Uint8Array<ArrayBuffer> {
  const bytes = new Uint8Array(2 + text.length * 2);
  const view = new DataView(bytes.buffer);
  view.setUint16(0, 0xfeff, true);
  for (let i = 0; i < text.length; i += 1) view.setUint16(2 + i * 2, text.charCodeAt(i), true);
  return bytes;
}

describe('the format a file name stands for', () => {
  it.each([
    ['workflow.json', 'json'],
    ['WORKFLOW.JSON', 'json'],
    ['pipeline.smk', 'snakemake'],
    ['Snakefile', 'snakemake'],
    ['snakefile', 'snakemake'],
    ['main.nf', 'nextflow'],
    ['tool.cwl', 'cwl'],
    ['Export example.cwl-bundle.json', 'cwl'],
    ['Export.CWL-Bundle.JSON', 'cwl'],
    ['galaxy.ga', 'galaxy'],
    ['notes.txt', null],
    ['reads', null],
    ['Snakefile.bak', null],
    ['workflow.json.gz', null],
    // Names every object has.
    ['x.constructor', null],
    ['x.toString', null],
    ['', null],
  ])('%s is %s', (name, format) => {
    expect(importFormatOf(name)).toBe(format);
  });

  it('knows a picture by its type or its name', () => {
    expect(isPngFile({ name: 'shot', type: 'image/png' })).toBe(true);
    expect(isPngFile({ name: 'shot.PNG', type: '' })).toBe(true);
    expect(isPngFile({ name: 'shot.jpg', type: 'image/jpeg' })).toBe(false);
  });
});

describe('what a file holds', () => {
  it('finds the workflow in a picture, and nothing in a picture without one or a file that is no picture', async () => {
    const workflow = workflowNamed('In a picture');
    expect(await workflowInPng(pngFile('a.png', workflow))).toMatchObject({ name: 'In a picture', nodes: workflow.nodes });
    expect(await workflowInPng(plainPng('b.png'))).toBeNull();
    expect(await workflowInPng(new File(['{"nodes":[],"edges":[]}'], 'c.png'))).toBeNull();
  });

  it('rejects when the picture or the text cannot be read', async () => {
    const gone = plainPng('gone.png');
    gone.arrayBuffer = () => Promise.reject(new DOMException('gone', 'NotFoundError'));
    await expect(workflowInPng(gone)).rejects.toThrow('gone');

    const failing = class extends EventTarget {
      error = new DOMException('a folder', 'NotReadableError');
      onerror: (() => void) | null = null;
      readAsText() { queueMicrotask(() => this.onerror?.()); }
    };
    const real = globalThis.FileReader;
    globalThis.FileReader = failing as unknown as typeof FileReader;
    try {
      await expect(readText(new File(['x'], 'folder.json'))).rejects.toThrow('a folder');
    } finally {
      globalThis.FileReader = real;
    }
  });

  it('reads text as UTF-8, and as UTF-16 where a byte order mark says so', async () => {
    const json = JSON.stringify(workflowNamed('Flujo de análisis'));
    expect(await readText(new File([json], 'a.json'))).toBe(json);
    expect(await readText(new File([utf16(json)], 'b.json'))).toBe(json);
  });
});

describe('what counts as a workflow', () => {
  const node = (id: string) => ({ id, type: 'debug' });
  const link = (from: string, to: string) => ({ from: { node: from, output: 'out' }, to: { node: to, input: 'in' } });

  it('takes nodes with ids of their own and links between them', () => {
    const workflow = { nodes: [node('a'), node('b')], edges: [link('a', 'b')] };
    expect(asWorkflow(workflow)).toBe(workflow);
    expect(asWorkflow({ nodes: [], edges: [] })).not.toBeNull();
  });

  it('leaves out how the steps of an exported pipeline run there, which the assistant would refuse', () => {
    const workflow = { name: 'QC', nodes: [node('a')], edges: [] };
    expect(asWorkflow({ ...workflow, portable: { steps: { a: {} } } })).toEqual(workflow);
  });

  it.each([
    ['to a missing node', link('a', 'missing')],
    ['in a flat form', { source: 'a', source_output: 'out', target: 'b', target_input: 'in' }],
    ['that is no object', 'junk'],
  ])('takes a workflow with a link %s, which is read or left out when it opens', (_what, edge) => {
    const workflow = { nodes: [node('a'), node('b')], edges: [edge] };
    expect(asWorkflow(workflow)).toBe(workflow);
  });

  it.each([
    ['nothing', null],
    ['a list', [node('a')]],
    ['other JSON', { a: 1 }],
    ['nodes without links', { nodes: [node('a')] }],
    ['a node without a type', { nodes: [{ id: 'a' }], edges: [] }],
    ['two nodes with one id', { nodes: [node('a'), node('a')], edges: [] }],
    ['links without nodes', { edges: [link('a', 'b')] }],
    ['links that are no list', { nodes: [node('a')], edges: { e: link('a', 'a') } }],
  ])('refuses %s', (_what, value) => {
    expect(asWorkflow(value)).toBeNull();
  });
});
