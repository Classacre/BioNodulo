// What a person reads when the website refused a cloud run for files the cloud
// machine does not have (422, details.missing_files).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CloudMissingFile } from '@bionodulo/contract';
import { getDefaultStore } from 'jotai';
import { CloudRunSubmissionError, submitCloudRun } from '../api/website';
import { describeMissingFiles } from '../features/runs/cloudFileRefusal';
import { submitWorkflowRun, type RunSubmissionHost } from '../features/runs/runSubmission';
import { setLanguage } from '../i18n';
import { flushLogs, logsAtom, setLogs } from '../state/logs';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import type { ObjectInfo, Workflow } from '../types';

const objectInfo: ObjectInfo = {
  input_file: { id: 'input_file', display_name: 'Input File', category: 'input', input_types: { required: { file: { type: 'FILE' } } } },
  campaign: { id: 'campaign', display_name: 'Campaign Config Builder', category: 'design', input_types: { required: { targets: { type: 'STRING', label: 'Target list' } } } },
};
const workflow: Workflow = {
  id: 'wf', version: '2.0', app: 'bionodulo', name: 'Design', description: '', edges: [], outputs: {},
  nodes: [
    { id: 'reads', type: 'input_file', position: [0, 0], params: {} },
    { id: 'sub', type: 'subgraph', position: [0, 0], ui: { title: 'Quality' }, params: { workflow: { edges: [], nodes: [
      { id: 'inner', type: 'input_file', position: [0, 0], params: {}, ui: { title: 'Patient reads' } },
    ] } } },
    { id: 'campaign', type: 'campaign', position: [0, 0], params: {} },
  ],
};
const missing = (path: string, over: Partial<CloudMissingFile> = {}): CloudMissingFile => ({
  node: 'reads', titles: ['Input File'], input: 'file', path, kind: 'file', whole_value: true, ...over,
});
const inText = (path: string) => missing(path, { node: 'campaign', titles: ['Campaign Config Builder'], input: 'targets', whole_value: false });
const say = (files: CloudMissingFile[], editorMode = true) => describeMissingFiles(files, workflow, { editorMode, objectInfo })!;

beforeEach(async () => {
  await setLanguage('en');
  setLogs([]);
  dismissAllNotifications();
});
afterEach(async () => {
  vi.unstubAllGlobals();
  await setLanguage('en');
});

describe('the words of the refusal', () => {
  it('names the step, the field and the file, and what to do in the hosted editor and on the desktop', () => {
    expect(say([missing('data/a.txt')])).toEqual({
      title: 'The cloud does not have these files',
      message: "Nothing was started or charged. 'data/a.txt' in Input File, field File. Upload the file in Files and choose it in the step, give a web address in an input step, or clear the field if the step does not need it.",
      line: "The cloud does not have these files. Nothing was started or charged. 'data/a.txt' in Input File, field File. Upload the file in Files and choose it in the step, give a web address in an input step, or clear the field if the step does not need it.",
    });
    expect(say([missing('data/a.txt')], false).message).toMatch(/field File\. Check that the file is still there, .* or press Run to run on this computer\.$/);
  });

  it('names a step inside a subgraph as the canvas does, or as the website did when it is no longer there', () => {
    const file = missing('data/a.txt', { node: 'sub/inner', titles: ['subgraph', 'Input File'] });
    expect(say([file]).message).toContain("'data/a.txt' in Quality / Patient reads, field File");
    expect(say([{ ...file, node: 'sub/deleted' }]).message).toContain("'data/a.txt' in subgraph / Input File, field File");
  });

  it('calls an upload by the name of its file', () => {
    expect(say([missing('uploads/7f1e/ffff-0000__my__reads.fq')]).message).toContain("'my__reads.fq' in Input File, field File");
  });

  it('names three of five files and all of them in the console', () => {
    const { message, line } = say(['a', 'b', 'c', 'd', 'e'].map(name => missing(`data/${name}.txt`)));
    expect(message).toContain("'data/c.txt' in Input File, field File; +2 more. Upload");
    expect(message).not.toContain('data/d.txt');
    expect(line).toContain("'data/e.txt' in Input File, field File. Upload");
  });

  it('never tells anyone to upload a file named inside a longer text', () => {
    expect(say([inText('data/egfp.fa')]).message).toBe(
      "A file named inside a longer text cannot be sent to the cloud. 'data/egfp.fa' in Campaign Config Builder, field Target list. If the step can take the file alone, put nothing else in the field; otherwise run this workflow on your own computer.",
    );
    const both = say([inText('data/egfp.fa'), missing('data/a.txt')]).message;
    expect(both).toMatch(/^Nothing was started or charged\. 'data\/a\.txt' .* A file named inside a longer text cannot be sent/);
  });

  it('says it in Spanish', async () => {
    await setLanguage('es');
    const { title, message } = say([missing('data/a.txt'), inText('data/egfp.fa')]);
    expect(title).toBe('La nube no tiene estos archivos');
    expect(message).toMatch(/^No se ha iniciado ni cobrado nada\. 'data\/a\.txt' en Input File, campo File\. Sube el archivo en Archivos/);
    expect(message).toContain('Un archivo nombrado dentro de un texto más largo no se puede enviar a la nube.');
    expect(say([missing('data/a.txt')], false).message).toContain('pulsa Ejecutar para ejecutarlo en este ordenador.');
  });
});

describe('a refused cloud run', () => {
  const host = (error: Error) => ({
    editorMode: true, objectInfo, validate: vi.fn(async () => ({ valid: true, errors: [], warnings: [] })),
    resolve: vi.fn(async () => null), submit: vi.fn(async () => { throw error; }),
    cloudRuns: { poll: vi.fn(), rememberSource: vi.fn(), reconcileSubmission: vi.fn() },
  }) as unknown as RunSubmissionHost;
  const nothing: Workflow = { ...workflow, nodes: [{ id: 'n', type: 'campaign', position: [0, 0], params: { targets: 'x' } }] };
  const press = (error: Error) => submitWorkflowRun({ workflow: nothing, mode: 'cloud' }, host(error));
  const files = ['a', 'b', 'c', 'd'].map(name => missing(`data/${name}.txt`));

  it('raises the title and the message, and writes every file to the console', async () => {
    await press(new CloudRunSubmissionError('Not started: ...', false, 'row', 422, files));
    const { title, message } = say(files);
    expect(getNotificationsSnapshot()).toEqual([expect.objectContaining({ title, message, tone: 'error' })]);
    flushLogs();
    expect(getDefaultStore().get(logsAtom).at(-1)).toMatchObject({ level: 'error', message: expect.stringContaining('data/d.txt') });
  });

  it('is reported as before when it names no file', async () => {
    await press(new CloudRunSubmissionError('Not enough credits', false, 'row', 402));
    expect(getNotificationsSnapshot()).toEqual([expect.objectContaining({ message: 'Not enough credits' })]);
  });

  it('brings the files of the website answer, and nothing from an answer without them', async () => {
    const answer = (details: unknown) => vi.stubGlobal('fetch', vi.fn(async () => (
      Response.json({ success: false, error: 'Not started: ...', details }, { status: 422 })
    )));
    answer({ code: 'files_missing', errors: [], warnings: [], missing_files: files });
    await expect(submitCloudRun('row')).rejects.toMatchObject({ message: 'Not started: ...', outcomeUnknown: false, missingFiles: files });
    answer({ code: 'workflow_invalid', errors: ['x'], warnings: [] });
    await expect(submitCloudRun('row')).rejects.toMatchObject({ message: 'Not started: ...', missingFiles: undefined });
  });
});
