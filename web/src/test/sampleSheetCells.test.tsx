// What a cell of a sample sheet is as a value of the input its column sets: the
// input's declaration decides, never what the workflow holds there now. An empty
// cell unsets the parameter, and a text that is no value stops the sheet.
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import BatchSampleSheetModal, { type SampleSheetRun } from '../components/modals/BatchSampleSheetModal';
import { setLanguage } from '../i18n';
import type { InputSpec, NodeMetadata, ObjectInfo, Workflow, WorkflowEdge, WorkflowNode, WorkflowParameter } from '../types';

function type(id: string, required: Record<string, InputSpec>, optional: Record<string, InputSpec> = {}): NodeMetadata {
  return { id, display_name: id, category: 'test', input_types: { required, optional } } as unknown as NodeMetadata;
}

const catalogue: ObjectInfo = {
  align: type('align', {
    threads: { type: 'INT', default: 4, min: 1, max: 64 },
    seed: { type: 'INT' },
  }, {
    quality: { type: 'INT' },
    ratio: { type: 'FLOAT', max: 1 },
    strict: { type: 'BOOLEAN' },
    mode: { type: 'STRING', default: 'fast', options: ['fast', 'exact'] },
    label: { type: 'STRING' },
    config: { type: 'JSON' },
    groups: { type: 'STRING', multiple: true, default: ['a'] },
    counts: { type: 'INT', multiple: true, default: [1] },
    species: { type: 'STRING', options: ['1', '5'], option_labels: { 1: 'Streptococcus pyogenes', 5: 'Escherichia coli' } },
  }),
  tag: type('tag', {
    label: { type: 'STRING' },
    note: { type: 'STRING', default: '' },
    separator: { type: 'STRING', options: ['', '_'] },
  }),
  trim: type('trim', { reads: { type: 'FILE' } }, {
    source: { type: 'STRING', default: 'none', options: ['none', 'files', 'keywords'] },
    reference: { type: 'STRING_LIST', default: [], options: ['adapters', 'phix'], options_when: { source: ['keywords'] } },
  }),
};

const align = (params: Record<string, unknown>, id = 'a'): WorkflowNode => ({ id, type: 'align', position: [0, 0], params, ui: { title: 'Align' } });

describe('a cell of a sample sheet', () => {
  const onSubmit = vi.fn<(runs: SampleSheetRun[]) => Promise<readonly string[]>>();
  const onClose = vi.fn();

  beforeEach(async () => {
    await setLanguage('en');
    onSubmit.mockReset().mockResolvedValue(['r']);
    onClose.mockReset();
  });
  afterEach(async () => { await setLanguage('en'); });

  function open(sheet: string[], nodes: WorkflowNode[], more: { edges?: WorkflowEdge[]; parameters?: WorkflowParameter[] } = {}) {
    const workflow: Workflow = {
      id: 'wf', version: '2.0', app: 'bionodulo', name: 'W', description: '', outputs: {}, edges: [], nodes, ...more,
    };
    render(<BatchSampleSheetModal workflow={workflow} objectInfo={catalogue} onClose={onClose} onSubmit={onSubmit} />);
    write(sheet);
  }
  const write = (sheet: string[]) => fireEvent.change(document.querySelector('textarea')!, { target: { value: sheet.join('\n') } });
  const queue = () => fireEvent.click(screen.getByRole('button', { name: /^Queue/ }));
  /** What each run that was sent holds for a parameter of its first step, as it is sent. */
  async function sent(key: string) {
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    const runs = JSON.parse(JSON.stringify(onSubmit.mock.calls[0][0])) as SampleSheetRun[];
    return runs.map(run => run.workflow.nodes[0].params[key]);
  }
  /** Queues the sheet and returns why it was not sent. */
  async function refused() {
    queue();
    const alert = await screen.findByRole('alert');
    expect(onSubmit).not.toHaveBeenCalled();
    return alert.textContent;
  }

  it('leaves a number unset where the cell is empty, and never runs that sample with 0', async () => {
    open(['sample,threads,quality', 's1,8,20', 's2,,', 's3,16'], [align({ threads: 4, seed: 1, quality: 30 })]);
    queue();
    expect(await sent('threads')).toEqual([8, undefined, 16]);
    expect(onSubmit.mock.calls[0][0].map(run => run.workflow.nodes[0].params.quality)).toEqual([20, undefined, undefined]);
  });

  it('names the empty cell of a number the step cannot do without', async () => {
    open(['sample,seed', 's1,7', 's2,'], [align({ seed: 3 })]);
    expect(await refused()).toBe('Row 2 (s2): column "seed" is empty, and Align needs it');
  });

  it('names the empty cell of a text the step cannot do without, also where the workflow holds one', async () => {
    open(['sample,label', 's1,case', 's2,'], [{ ...align({ label: 'x', note: 'n', separator: '_' }), type: 'tag' }]);
    expect(await refused()).toBe('Row 2 (s2): column "label" is empty, and Align needs it');
  });

  it('keeps an empty text that is the default or one of the choices', async () => {
    open(['sample,label,note,separator', 's1,case,n,_', 's2,control,,'], [{ ...align({ label: 'x', note: 'n', separator: '_' }), type: 'tag' }]);
    queue();
    expect(await sent('note')).toEqual(['n', '']);
    expect(onSubmit.mock.calls[0][0].map(run => run.workflow.nodes[0].params.separator)).toEqual(['_', '']);
  });

  it.each([
    ['unset', {}],
    ['null', { quality: null }],
    ['text', { quality: '7' }],
  ])('sends a number as a number when the workflow holds the field as: %s', async (_name, held) => {
    open(['sample,quality', 's1,8', 's2,0'], [align({ seed: 1, ...held })]);
    queue();
    expect(await sent('quality')).toEqual([8, 0]);
  });

  it('stops at a text that is no value, and names the row, the column and the reason', async () => {
    open(['sample,threads,ratio', 's1,8,0.5', 's2,many,2', 's3,100,NA'], [align({ threads: 4, seed: 1, ratio: 0.1 })]);
    expect(await refused()).toBe([
      'Row 2 (s2): column "threads" holds "many". Align: Enter a number, like 1500 or 0.5',
      'Row 2 (s2): column "ratio" holds "2". Align: Must be at most 1',
      'Row 3 (s3): column "threads" holds "100". Align: Must be at most 64',
      'and 1 more',
    ].join('\n'));
    write(['sample,threads,ratio', 's1,8,0.5', 's2,2,1', 's3,64,"0,25"']);
    queue();
    expect(await sent('threads')).toEqual([8, 2, 64]);
    expect(onSubmit.mock.calls[0][0].map(run => run.workflow.nodes[0].params.ratio)).toEqual([0.5, 1, 0.25]);
  });

  it('takes only the choices of a list, and yes and no for a yes/no field', async () => {
    open(['sample,mode,strict', 's1,exact,yes', 's2,,No', 's3,slow,maybe'], [align({ seed: 1, mode: 'fast', strict: false })]);
    expect(await refused()).toBe([
      'Row 3 (s3): column "mode" holds "slow". Align: Enter one of: fast, exact',
      'Row 3 (s3): column "strict" holds "maybe". Align: Enter true or false',
    ].join('\n'));
    write(['sample,mode,strict', 's1,exact,yes', 's2,,No', 's3,fast,']);
    queue();
    expect(await sent('mode')).toEqual(['exact', undefined, 'fast']);
    expect(onSubmit.mock.calls[0][0].map(run => run.workflow.nodes[0].params.strict)).toEqual([true, false, undefined]);
  });

  it('reads JSON and lists as such, and leaves a text a text', async () => {
    open(['sample\tconfig\tgroups\tlabel', 's1\t"{""a"": 1}"\t"[""x"", ""y""]"\t007', 's2\t\t\t'], [align({ seed: 1, config: '', groups: ['a'], label: '' })]);
    queue();
    expect(await sent('config')).toEqual([{ a: 1 }, undefined]);
    const params = onSubmit.mock.calls[0][0].map(run => run.workflow.nodes[0].params);
    expect(params.map(({ groups }) => groups)).toEqual([['x', 'y'], undefined]);
    expect(params.map(({ label }) => label)).toEqual(['007', undefined]);
  });

  it('takes several values from one cell, one on each line, as a spreadsheet saves it', async () => {
    const step = align({ seed: 1, groups: ['a'], counts: [1] });
    open(['sample,groups,counts,label', 's1,"Control', 'Day 2, late","2', '3",x', 's2,Control,4,y', 's3,"[""a"", ""b""]","[5, 6]",z'], [step]);
    expect(screen.getByText('3 rows, 4 columns (CSV)')).toBeInTheDocument();
    // Said once for each column that takes several.
    expect(screen.getAllByText('Several values: one per line in the cell, and the cell between double quotes')).toHaveLength(2);
    queue();
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    const params = onSubmit.mock.calls[0][0].map(run => run.workflow.nodes[0].params);
    expect(params.map(({ groups }) => groups)).toEqual([['Control', 'Day 2, late'], 'Control', ['a', 'b']]);
    expect(params.map(({ counts }) => counts)).toEqual([[2, 3], 4, [5, 6]]);
    expect(params.map(({ label }) => label)).toEqual(['x', 'y', 'z']);
  });

  it('keeps a pattern that starts with a bracket a text, and names a list that is not complete', async () => {
    open(['sample\tgroups', 's1\t[ACGT]+', 's2\t[12]', 's3\t["a", "b"]'], [align({ seed: 1, groups: ['a'] })]);
    queue();
    expect(await sent('groups')).toEqual(['[ACGT]+', '[12]', ['a', 'b']]);
    write(['sample\tgroups', 's1\t["a", "b"']);
    onSubmit.mockClear();
    expect(await refused()).toBe('Row 1 (s1): column "groups" holds "["a", "b"". Align: Enter valid JSON');
  });

  it('reads quotes only where they enclose a whole cell', async () => {
    open(['sample,label', 's1,"5"" primer"', 's2,5" primer', 's3,"open', 's4, "a, b" ', 's5,"a"b'], [align({ seed: 1 })]);
    queue();
    expect(await sent('label')).toEqual(['5" primer', '5" primer', '"open', 'a, b', '"a"b']);
  });

  it('stops at a row with more cells than columns: a comma has moved its values', async () => {
    open(['sample,label,quality', 's1,a, b,20', 's2,c,30,', 's3,d,40,,'], [align({ seed: 1 })]);
    expect(await refused()).toBe(
      'Row 1 (s1): column "quality" holds "b". Align: Enter a number, like 1500 or 0.5\n'
      + 'Row 1 (s1): column "(column 4)" holds "20". The first row has no such column. Put a cell with a comma in it between double quotes',
    );
    write(['sample,label,quality', 's1,"a, b",20', 's2,c,30,', 's3,d,40,,']);
    queue();
    expect(await sent('quality')).toEqual([20, 30, 40]);
  });

  it('takes a choice by the name the step gives it or by its value, and shows and names them that way', async () => {
    open(['sample,species', 's1,Escherichia coli', 's2,1', 's3,Salmonella'], [align({ seed: 1 })]);
    expect(screen.getByText('Choices: Streptococcus pyogenes (1), Escherichia coli (5)')).toBeInTheDocument();
    expect(await refused()).toBe(
      'Row 3 (s3): column "species" holds "Salmonella". Align: Enter one of: Streptococcus pyogenes (1), Escherichia coli (5)');
    write(['sample,species', 's1,Escherichia coli', 's2,1']);
    queue();
    expect(await sent('species')).toEqual(['5', '1']);
  });

  it('offers a field that is unset in the workflow, but takes the step that holds the name first', () => {
    open(['sample,quality,seed', 's1,8,1'], [align({}), align({ quality: 3 }, 'b')]);
    const chosen = Array.from(document.querySelectorAll('select')).map(select => select.value);
    expect(chosen).toEqual(['__name__', 'b::quality', 'a::seed']);
  });

  it('does not offer an input that a link feeds: the run would use the link', () => {
    open(['sample,reads', 's1,/data/1.fq'], [{ id: 't', type: 'trim', position: [0, 0], params: { reads: '' } }], {
      edges: [{ id: 'e', from: { node: 'x', output: 'file' }, to: { node: 't', input: 'reads' } }],
    });
    expect(screen.queryByRole('option', { name: 't -> reads' })).not.toBeInTheDocument();
    expect(Array.from(document.querySelectorAll('select')).map(select => select.value)).toEqual(['__name__', '__skip__']);
  });

  it('judges a choice by the other cells of its row', async () => {
    const trim: WorkflowNode = { id: 't', type: 'trim', position: [0, 0], params: { reads: '/r.fq', source: 'none', reference: [] }, ui: { title: 'Trim' } };
    open(['sample,source,reference', 's1,files,/ref/a.fa', 's2,keywords,phix', 's3,keywords,/ref/a.fa'], [trim]);
    expect(await refused()).toBe('Row 3 (s3): column "reference" holds "/ref/a.fa". Trim: Enter one or more, separated by commas: adapters, phix');
    write(['sample,source,reference', 's1,files,/ref/a.fa', 's2,keywords,phix', 's3,,']);
    queue();
    expect(await sent('reference')).toEqual([['/ref/a.fa'], ['phix'], undefined]);
  });

  it('names a wrong or missing value of a workflow parameter instead of failing', async () => {
    const parameters: WorkflowParameter[] = [{ name: 'depth', type: 'INT', required: true, value: 5 }, { name: 'tag', type: 'STRING', required: false }];
    open(['sample,depth,tag', 's1,deep,x', 's2,,'], [align({ seed: 1 })], { parameters });
    expect(await refused()).toBe([
      'Row 1 (s1): column "depth" holds "deep". Parameter \'depth\' requires an integer',
      'Row 2 (s2): column "depth" is empty. Parameter \'depth\' requires an integer',
    ].join('\n'));
    write(['sample,depth,tag', 's1,30,x', 's2,5,']);
    queue();
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    expect(onSubmit.mock.calls[0][0].map(run => run.parameters)).toEqual([{ depth: 30, tag: 'x' }, { depth: 5 }]);
  });

  it('says what an empty cell means', () => {
    open(['sample,quality', 's1,'], [align({ seed: 1 })]);
    expect(screen.getByText(/^An empty cell clears the parameter in that row/)).toBeInTheDocument();
  });

  describe('and the column it stands in', () => {
    const selects = () => [...document.querySelectorAll('select')];
    const targets = () => selects().map(select => select.value);
    const choose = (index: number, value: string) => fireEvent.change(selects()[index], { target: { value } });
    const two = () => [align({ threads: 4, quality: 30, seed: 1 })];

    it('sets what its header says when a corrected sheet has the columns in another order', async () => {
      open(['sample,threads,quality', 's1,16,20'], two());
      expect(targets()).toEqual(['__name__', 'a::threads', 'a::quality']);
      write(['sample,quality,threads', 's1,20,16']);
      expect(targets()).toEqual(['__name__', 'a::quality', 'a::threads']);
      queue();
      expect(await sent('threads')).toEqual([16]);
      expect(await sent('quality')).toEqual([20]);
    });

    it('sets what its header says when a corrected sheet has one more column in front of it', async () => {
      open(['sample,quality', 's1,20'], two());
      write(['sample,threads,quality', 's1,16,20']);
      expect(targets()).toEqual(['__name__', 'a::threads', 'a::quality']);
    });

    it('keeps what the person chose for it, by its name, wherever it stands in the next sheet', async () => {
      open(['sample,depth,quality', 's1,16,20'], two());
      expect(targets()).toEqual(['__name__', '__skip__', 'a::quality']);
      choose(1, 'a::threads');
      choose(2, '__skip__');
      write(['quality,sample,Depth', '20,s1,16']);
      expect(targets()).toEqual(['__skip__', '__name__', 'a::threads']);
      // Another name in the same place is another column.
      write(['quality,sample,seed', '20,s1,16']);
      expect(targets()).toEqual(['__skip__', '__name__', 'a::seed']);
      write(['']);
      write(['quality,sample,depth', '20,s1,16']);
      expect(targets()).toEqual(['a::quality', '__name__', '__skip__']);
    });

    it('keeps a choice for a column without a name, or with the name of another, only while the first row stays', () => {
      open(['sample,,depth,depth', 's1,1,2,3'], two());
      choose(1, 'a::threads');
      choose(3, 'a::seed');
      write(['sample,,depth,depth', 's1,4,5,6']);
      expect(targets()).toEqual(['__name__', 'a::threads', '__skip__', 'a::seed']);
      write(['sample,depth,,depth', 's1,5,4,6']);
      expect(targets()).toEqual(['__name__', '__skip__', '__skip__', '__skip__']);
    });

    it('is refused when another one sets the same, and both are named', async () => {
      open(['sample,quality,Q30', 's1,20,30'], two());
      choose(2, 'a::quality');
      const why = 'Columns "quality", "Q30" set the same thing: Align -> quality. Keep one of them and skip the others.';
      expect(screen.getAllByText(why)).toHaveLength(2);
      expect(await refused()).toBe(why);
      choose(1, '__skip__');
      expect(screen.queryAllByText(why)).toHaveLength(1);
      queue();
      expect(await sent('quality')).toEqual([30]);
    });

    it('is told by its place when the other one has its name, and the run name counts as well', async () => {
      open(['sample,quality,quality,id', 's1,20,30,x'], two());
      choose(3, '__name__');
      // The match by name gives way to the choice; a second choice does not.
      expect(targets()[0]).toBe('__skip__');
      choose(0, '__name__');
      expect(await refused()).toBe([
        'Columns "sample", "id" set the same thing: the run name. Keep one of them and skip the others.',
        'Columns "quality (column 2)", "quality (column 3)" set the same thing: Align -> quality. Keep one of them and skip the others.',
      ].join('\n'));
    });

    it('may have any name, also one every object has', () => {
      open(['sample,constructor,__proto__', 's1,1,2'], two());
      expect(targets()).toEqual(['__name__', '__skip__', '__skip__']);
    });

    it('can come from the same file again once that was corrected', async () => {
      open(['sample'], two());
      const input = document.querySelector<HTMLInputElement>('input[type="file"]')!;
      // jsdom does not let a test give an input a value; a browser clears it.
      let value = 'C:\\fakepath\\sheet.csv';
      Object.defineProperty(input, 'value', { get: () => value, set: (next: string) => { value = next; }, configurable: true });
      fireEvent.change(input, { target: { files: [new File(['sample,threads\ns1,16'], 'sheet.csv')] } });
      await waitFor(() => expect(targets()).toEqual(['__name__', 'a::threads']));
      expect(value).toBe('');
    });
  });
});
