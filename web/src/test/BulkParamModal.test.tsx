import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { ModalHost } from '../features/modals/ModalHost';
import { closeModal, openModal } from '../features/modals/modalRegistry';
import { setLanguage } from '../i18n';
import { dismissAllNotifications } from '../state/notifications';
import { nodeCatalogAtom, openWorkflowAtom } from '../state/openTab';
import { enterSubgraphAtom, resetSubgraphNavAtom } from '../state/subgraphNav';
import type { InputSpec, NodeMetadata, ObjectInfo, Workflow, WorkflowEdge, WorkflowNode } from '../types';
import { installTestCommands, type TestCommands } from './helpers/commands';

function node(partial: Partial<WorkflowNode> & Pick<WorkflowNode, 'id' | 'params'>): WorkflowNode {
  return {
    id: partial.id,
    type: partial.type ?? 'tool',
    position: partial.position ?? [0, 0],
    params: partial.params,
    node_info: partial.node_info,
    parentId: partial.parentId,
    ui: partial.ui,
  };
}

describe('BulkParamModal i18n', () => {
  it('renders shared-parameter chrome from the active locale', async () => {
    const { default: BulkParamModal } = await import('../components/modals/BulkParamModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <BulkParamModal
        nodes={[
          node({ id: 'align-1', params: { threads: 4, preset: 'fast' } }),
          node({ id: 'align-2', params: { threads: 8, preset: 'fast' } }),
        ]}
        objectInfo={{}}
        onApply={() => undefined}
        onClose={() => undefined}
      />,
    );

    expect(screen.getByRole('dialog', { name: 'Edición masiva de parámetros' })).toBeInTheDocument();
    expect(screen.getByText(/Editando parámetros compartidos por/)).toBeInTheDocument();
    expect(screen.getByText('2')).toBeInTheDocument();
    expect(screen.getByText(/nodos seleccionados\./)).toBeInTheDocument();
    expect(screen.getByPlaceholderText('[varios]')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Aplicar a 2 nodos' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Cancelar' })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('threads'), { target: { value: '16' } });

    expect(screen.getByRole('button', { name: 'Aplicar a 2 nodos' })).toBeEnabled();
    expect(screen.getByTitle('No cambiar este parámetro')).toBeInTheDocument();
  });

  it('renders no-shared-parameter empty state from the active locale', async () => {
    const { default: BulkParamModal } = await import('../components/modals/BulkParamModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <BulkParamModal
        nodes={[
          node({ id: 'fastqc', params: { reads: 'sample.fastq.gz' } }),
          node({ id: 'multiqc', params: { report: 'multiqc.html' } }),
        ]}
        objectInfo={{}}
        onApply={() => undefined}
        onClose={() => undefined}
      />,
    );

    expect(screen.getByText('Ningún parámetro es común a todos los nodos seleccionados.')).toBeInTheDocument();
    expect(screen.getByText('Los nodos seleccionados no comparten claves de parámetros. Elige nodos del mismo tipo o un subconjunto compatible para editarlos en bloque.')).toBeInTheDocument();
  });
});

/** A node type of the catalogue. */
function type(id: string, required: Record<string, InputSpec>, optional: Record<string, InputSpec> = {}): NodeMetadata {
  return { id, display_name: id, category: 'test', input_types: { required, optional } } as unknown as NodeMetadata;
}

const catalogue: ObjectInfo = {
  align: type('align', {
    threads: { type: 'INT', default: 4, min: 1, max: 64 },
    reads: { type: 'STRING' },
    seed: { type: 'INT' },
  }, {
    quality: { type: 'INT' },
    ratio: { type: 'FLOAT', max: 1 },
    phred: { type: 'INT', options: [33, 64] },
    strict: { type: 'BOOLEAN' },
    extra: { type: 'STRING' },
    note: { type: 'STRING', default: '' },
    separator: { type: 'STRING', options: ['\t', ',', 'space'] },
    config: { type: 'JSON' },
    outputs: { type: 'STRING_LIST', default: ['tsv', 'gff3'], options: ['tsv', 'gff3', 'gbff', 'plot'] },
    panels: { type: 'STRING', multiple: true, options: ['fusion', 'circos', 'a, b'] },
    start: { type: '*' },
    groups: { type: 'STRING', multiple: true },
    counts: { type: 'INT', multiple: true, min: 1 },
    source: { type: 'STRING', default: 'none', options: ['none', 'files', 'keywords'] },
    reference: { type: 'STRING_LIST', default: [], options: ['adapters', 'phix'], options_when: { source: ['keywords'] } },
    species: { type: 'STRING', options: ['1', '5', '16'], option_labels: { 1: 'Streptococcus pyogenes', 5: 'Escherichia coli', 16: 'Clostridium neonatale' } },
  }),
  sort: type('sort', { threads: { type: 'INT', default: 1, max: 16 }, quality: { type: 'STRING' }, ratio: { type: 'INT' } }),
};

describe('a bulk edit of the open workflow', () => {
  let commands: TestCommands;

  beforeEach(async () => {
    await setLanguage('en');
    commands = installTestCommands();
    getDefaultStore().set(nodeCatalogAtom, catalogue);
  });
  afterEach(() => {
    act(() => { closeModal('bulkParams'); dismissAllNotifications(); });
    commands.dispose();
    getDefaultStore().set(resetSubgraphNavAtom);
    getDefaultStore().set(openWorkflowAtom, null);
    getDefaultStore().set(nodeCatalogAtom, {});
  });

  /** Opens the dialog for all of these nodes. */
  async function open(nodes: WorkflowNode[], edges: WorkflowEdge[] = [], nodeIds = nodes.map(({ id }) => id)) {
    const workflow: Workflow = { id: 'wf', version: '2.0', app: 'bionodulo', name: 'W', description: '', nodes, edges, outputs: {} };
    getDefaultStore().set(openWorkflowAtom, workflow);
    render(<ModalHost />);
    act(() => openModal('bulkParams', { nodeIds }));
    await screen.findByRole('dialog', { name: 'Bulk parameter edit' });
  }
  const aligners = (...params: Array<Record<string, unknown>>) => params.map((values, index) => node({ id: `n${index}`, type: 'align', params: values }));
  const field = (key: string) => screen.getByRole<HTMLInputElement>('textbox', { name: key });
  const enter = (key: string, ...texts: string[]) => texts.forEach(text => fireEvent.change(field(key), { target: { value: text } }));
  const apply = () => fireEvent.click(screen.getByRole('button', { name: /^Apply to/ }));
  /** What each node holds for the parameter after the edit, as it is saved. */
  const saved = (key: string) => {
    expect(commands.services.editNodes).toHaveBeenCalledTimes(1);
    const nodes = JSON.parse(JSON.stringify(commands.services.editNodes.mock.calls[0][0])) as WorkflowNode[];
    return nodes.map(({ params }) => params[key]);
  };

  it('unsets a number that was typed and deleted again, and never writes a 0', async () => {
    await open(aligners({ threads: 8, seed: 5 }, { threads: 2, seed: 5 }, { threads: 8, seed: 7 }));
    enter('threads', '16', '');
    enter('seed', '1', ' ');
    expect(field('threads').placeholder).toBe('[cleared]');
    apply();
    expect(saved('threads')).toEqual([undefined, undefined, undefined]);
    expect(saved('seed')).toEqual([undefined, undefined, undefined]);
  });

  it('writes a 0 that was typed', async () => {
    await open(aligners({ seed: 5 }, { seed: 6 }));
    enter('seed', '0');
    apply();
    expect(saved('seed')).toEqual([0, 0]);
  });

  it.each([
    ['unset', { quality: undefined }],
    ['null', { quality: null }],
    ['text', { quality: '7' }],
    ['not stored', {}],
  ])('stores a number as a number when the first node holds it as: %s', async (_name, first) => {
    await open(aligners(first, { quality: 20 }, { quality: 30 }));
    enter('quality', '8');
    apply();
    expect(saved('quality')).toEqual([8, 8, 8]);
  });

  it('offers a parameter that is unset on every node, so what was cleared can be set again', async () => {
    await open(aligners({}, {}));
    expect(field('quality').placeholder).toBe('Use tool default');
    // Without a stored value the declared default is in effect.
    expect(field('threads').placeholder).toBe('4');
    enter('quality', '8');
    apply();
    expect(saved('quality')).toEqual([8, 8]);
  });

  it('does not apply a text that is no number, and says why beside the field', async () => {
    await open(aligners({ threads: 8, ratio: 0.5 }, { threads: 8, ratio: 0.5 }));
    enter('threads', 'many');
    enter('ratio', '0,25');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    apply();
    expect(commands.services.editNodes).not.toHaveBeenCalled();
    expect(screen.getByRole('alert')).toHaveTextContent('Enter a number, like 1500 or 0.5');
    expect(field('threads')).toHaveFocus();
    expect(field('threads')).toHaveAccessibleDescription('Enter a number, like 1500 or 0.5');
    expect(field('ratio')).not.toHaveAttribute('aria-invalid');

    enter('threads', '100');
    expect(screen.getByRole('alert')).toHaveTextContent(/^Must be at most 64$/);
    enter('threads', '2.5');
    expect(screen.getByRole('alert')).toHaveTextContent('Enter a whole number');
    enter('threads', '12');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    apply();
    expect(saved('threads')).toEqual([12, 12]);
    expect(saved('ratio')).toEqual([0.25, 0.25]);
  });

  it('shows the reason once the field is left, and takes it away with the edit', async () => {
    await open(aligners({ threads: 8 }, { threads: 8 }));
    enter('threads', 'x');
    fireEvent.blur(field('threads'));
    expect(screen.getByRole('alert')).toBeInTheDocument();
    fireEvent.click(screen.getByTitle("Don't change this parameter"));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Apply to 2 nodes' })).toBeDisabled();
  });

  it('stores the option a choice names: a number of a list of numbers, a separator as it is', async () => {
    await open(aligners({ phred: undefined, separator: ',' }, { phred: '33', separator: ',' }));
    enter('phred', '50');
    enter('separator', '\t');
    apply();
    expect(screen.getByRole('alert')).toHaveTextContent('Enter one of: 33, 64');
    enter('phred', '64');
    apply();
    expect(saved('phred')).toEqual([64, 64]);
    expect(saved('separator')).toEqual(['\t', '\t']);
  });

  it('takes one or several choices where the input gathers them, by name or as the list the field shows', async () => {
    const values = { outputs: ['plot'], panels: ['fusion'] };
    await open(aligners(values, { outputs: ['plot'] }));
    expect(field('outputs').placeholder).toBe('plot');
    enter('outputs', 'tsv, gff4');
    enter('panels', '["fusion", "circle"]');
    apply();
    expect(commands.services.editNodes).not.toHaveBeenCalled();
    expect(screen.getAllByRole('alert').map(alert => alert.textContent)).toEqual([
      'Enter one or more, separated by commas: tsv, gff3, gbff, plot',
      'Enter one or more, separated by commas: fusion, circos, a, b',
    ]);
    enter('outputs', '["tsv", "gff3"');
    expect(screen.getAllByRole('alert')[0]).toHaveTextContent('Enter valid JSON');
    enter('outputs', 'tsv, gff3');
    enter('panels', '["fusion", "circos"]');
    apply();
    expect(saved('outputs')).toEqual([['tsv', 'gff3'], ['tsv', 'gff3']]);
    expect(saved('panels')).toEqual([['fusion', 'circos'], ['fusion', 'circos']]);
  });

  it.each([
    ['one name', 'circos', ['circos']],
    ['a name with a comma in it', 'a, b', ['a, b']],
    ['none of them', '[]', []],
    ['an emptied field', '', undefined],
  ])('stores choices as a list: %s', async (_name, text, expected) => {
    await open(aligners({ panels: ['fusion'] }, { panels: ['circos'] }));
    enter('panels', 'x', text);
    apply();
    expect(saved('panels')).toEqual([expected, expected]);
  });

  it.each([
    ['a number', 0, '5', 5],
    ['a number, emptied', 4, '', undefined],
    ['a number, and a word is typed', 0, 'sum', 'sum'],
    ['yes or no', true, 'false', false],
    ['yes or no, emptied', true, '', undefined],
    ['yes or no, and a word is typed', true, 'maybe', 'maybe'],
    ['text', 'a', '5', '5'],
  ])('keeps the kind of value an input that takes anything holds: %s', async (_name, held, text, expected) => {
    await open(aligners({ start: null }, { start: held }));
    enter('start', 'x', text);
    apply();
    expect(saved('start')).toEqual([expected, expected]);
  });

  it('reads yes/no values and JSON by their declaration, and unsets text as the field of the node does', async () => {
    const values = { strict: true, config: { a: 1 }, extra: 'x', note: 'x', reads: 'x' };
    await open(aligners({ strict: undefined }, values, values).map(item => ({ ...item, params: { config: '', extra: '', note: '', reads: '', ...item.params } })));
    enter('strict', 'maybe');
    enter('config', '{"a": 2');
    apply();
    expect(screen.getAllByRole('alert').map(alert => alert.textContent)).toEqual(['Enter valid JSON', 'Enter true or false']);
    enter('strict', 'No');
    enter('config', '{"a": 2}');
    for (const key of ['extra', 'note', 'reads']) enter(key, 'y', '');
    apply();
    expect(saved('strict')).toEqual([false, false, false]);
    expect(saved('config')).toEqual([{ a: 2 }, { a: 2 }, { a: 2 }]);
    expect(saved('extra')).toEqual([undefined, undefined, undefined]);
    expect(saved('note')).toEqual(['', '', '']);
    expect(saved('reads')).toEqual(['', '', '']);
  });

  it('stores a list that is typed as one where the input takes several values', async () => {
    await open(aligners({ groups: ['a'], counts: [1] }, {}));
    enter('groups', '["a", "b"');
    enter('counts', '[2, 0]');
    apply();
    expect(screen.getAllByRole('alert').map(alert => alert.textContent)).toEqual(['Must be at least 1', 'Enter valid JSON']);
    enter('groups', '["a", "b"]');
    enter('counts', '[2, 3]');
    apply();
    expect(saved('groups')).toEqual([['a', 'b'], ['a', 'b']]);
    expect(saved('counts')).toEqual([[2, 3], [2, 3]]);
  });

  it('takes one value on each line where the input takes several, says so, and shows what is held the same way', async () => {
    await open(aligners({ groups: ['a', 'b'], counts: 4 }, { groups: ['a', 'b'], counts: 4 }));
    expect(field('groups').placeholder).toBe('a\nb');
    expect(field('groups')).toHaveAccessibleDescription('Several values: one per line');
    expect(field('reads')).not.toHaveAccessibleDescription();
    enter('groups', 'x, y\nz');
    enter('counts', '2\n3');
    apply();
    expect(saved('groups')).toEqual([['x, y', 'z'], ['x, y', 'z']]);
    expect(saved('counts')).toEqual([[2, 3], [2, 3]]);
  });

  it.each(['[ACGT]+', '[12]', 'red blue', 'a,b'])('keeps %s one text where the input takes several', async text => {
    await open(aligners({ groups: ['a'] }, {}));
    enter('groups', text);
    apply();
    expect(saved('groups')).toEqual([text, text]);
  });

  it('shows the names a step gives its choices, takes a name or the stored value, and names them in the reason', async () => {
    await open(aligners({ species: '5' }, { species: '5' }));
    const box = screen.getByRole<HTMLInputElement>('combobox', { name: 'species' });
    expect(box.placeholder).toBe('Escherichia coli (5)');
    expect(Array.from(box.list?.options ?? []).map(option => option.value))
      .toEqual(['Streptococcus pyogenes (1)', 'Escherichia coli (5)', 'Clostridium neonatale (16)']);
    fireEvent.change(box, { target: { value: 'Salmonella' } });
    apply();
    expect(screen.getByRole('alert'))
      .toHaveTextContent('Enter one of: Streptococcus pyogenes (1), Escherichia coli (5), Clostridium neonatale (16)');
    fireEvent.change(box, { target: { value: 'clostridium neonatale' } });
    apply();
    expect(saved('species')).toEqual(['16', '16']);
  });

  it.each(['1', 'Streptococcus pyogenes', 'Streptococcus pyogenes (1)'])('stores the value of the choice that is called %s', async text => {
    await open(aligners({ species: '5' }, {}));
    fireEvent.change(screen.getByRole('combobox', { name: 'species' }), { target: { value: text } });
    apply();
    expect(saved('species')).toEqual(['1', '1']);
  });

  it.each([
    ['a file, with the source set in the same edit', { source: 'keywords' }, 'files', '/ref/a.fa', ['/ref/a.fa']],
    ['two files', { source: 'files' }, null, '/ref/a.fa, /ref/b.fa', ['/ref/a.fa', '/ref/b.fa']],
    ['one of the names, where only names count', { source: 'keywords' }, null, 'phix', ['phix']],
  ])('takes a text beside the options where they are not all the input takes: %s', async (_name, held, source, text, expected) => {
    await open(aligners(held, held));
    if (source) enter('source', source);
    enter('reference', text);
    apply();
    expect(saved('reference')).toEqual([expected, expected]);
  });

  it('refuses a wrong name where only the options count, also when that is set in the same edit', async () => {
    await open(aligners({ source: 'files' }, { source: 'files' }));
    enter('reference', 'phx');
    enter('source', 'keywords');
    apply();
    expect(commands.services.editNodes).not.toHaveBeenCalled();
    expect(screen.getByRole('alert')).toHaveTextContent('Enter one or more, separated by commas: adapters, phix');
  });

  it('leaves out a parameter that a link feeds, and says where it does so on some nodes only', async () => {
    const feeds = (id: string, input: string): WorkflowEdge => ({ id: `${id}-${input}`, from: { node: 'x', output: 'o' }, to: { node: id, input } });
    const nodes = aligners({ threads: 2, seed: 1 }, { threads: 4, seed: 1 }).map((item, index) => ({ ...item, ui: { title: `Align ${index + 1}` } }));
    await open(nodes, [feeds('n0', 'seed'), feeds('n1', 'seed'), feeds('n1', 'threads')]);
    expect(screen.queryByRole('textbox', { name: 'seed' })).not.toBeInTheDocument();
    expect(field('threads').placeholder).toBe('2');
    expect(screen.getByText('Set by a link on Align 2: not changed there')).toBeInTheDocument();
    enter('threads', '8');
    apply();
    expect(saved('threads')).toEqual([8, 4]);
  });

  describe('inside a group', () => {
    const group = (id: string, nodes: WorkflowNode[], more: Record<string, unknown> = {}) => node({
      id, type: 'subgraph', params: { workflow: { name: id, nodes, edges: [{ id: 'e', from: { node: 'n0', output: 'o' }, to: { node: 'n1', input: 'reads' } }] }, input_ports: [], output_ports: [], ...more },
    });
    const enterGroup = (...path: string[]) => path.forEach(nodeId => (
      getDefaultStore().set(enterSubgraphAtom, { owner: 'wf', level: { nodeId, title: nodeId } })));
    const inner = (host: WorkflowNode) => (host.params.workflow as { nodes: WorkflowNode[] }).nodes;
    const outside: WorkflowEdge[] = [{ id: 'out', from: { node: 'a', output: 'o' }, to: { node: 'g', input: 'seed' } }];

    it('changes the steps selected there and nothing else, in one update of the workflow', async () => {
      const steps = aligners({ threads: 2 }, { threads: 4 }, { threads: 6 });
      const nodes = [node({ id: 'n0', type: 'align', params: { threads: 1 } }), group('g', steps)];
      enterGroup('g');
      await open(nodes, outside, ['g.n0', 'g.n1']);
      expect(screen.getByRole('button', { name: 'Apply to 2 nodes' })).toBeInTheDocument();
      enter('threads', '8');
      apply();
      expect(commands.services.editNodes).toHaveBeenCalledTimes(1);
      const [next, edges] = commands.services.editNodes.mock.calls[0] as [WorkflowNode[], WorkflowEdge[]];
      expect(edges).toEqual(outside);
      expect(next[0]).toBe(nodes[0]);
      expect(inner(next[1]).map(({ id, params }) => [id, params.threads])).toEqual([['n0', 8], ['n1', 8], ['n2', 6]]);
      expect(next[1]).toEqual(group('g', inner(next[1])));
    });

    it('works in a group inside a group', async () => {
      const deep = group('deep', aligners({ threads: 2 }, { threads: 4 }));
      enterGroup('g', 'deep');
      await open([group('g', [deep, ...aligners({ threads: 1 })])], [], ['g.deep.n0', 'g.deep.n1']);
      enter('threads', '');
      enter('threads', '1', '');
      apply();
      const [next] = commands.services.editNodes.mock.calls[0] as [WorkflowNode[]];
      const [host, beside] = inner(next[0]);
      expect(inner(host).map(({ params }) => params)).toEqual([{ threads: undefined }, { threads: undefined }]);
      expect(beside.params).toEqual({ threads: 1 });
    });

    it('leaves out what the outside of the group feeds', async () => {
      const ports = { input_ports: [{ name: 'in_seed', type: 'INT', innerNodeId: 'n0', innerSlot: 'seed' }] };
      enterGroup('g');
      await open([group('g', aligners({ threads: 2, seed: 1 }, { threads: 2, seed: 1 }), ports)], outside, ['g.n0', 'g.n1']);
      enter('seed', '9');
      apply();
      const [next] = commands.services.editNodes.mock.calls[0] as [WorkflowNode[]];
      expect(inner(next[0]).map(({ params }) => params.seed)).toEqual([1, 9]);
    });
  });

  it('gives nodes that declare the same name differently each their own type, and names the one that refuses', async () => {
    await open([
      node({ id: 'a', type: 'align', params: { quality: 1, ratio: 0.5 } }),
      node({ id: 's', type: 'sort', params: { quality: 'high', ratio: 1 } }),
    ]);
    enter('quality', '8');
    enter('threads', '32');
    apply();
    expect(screen.getByRole('alert')).toHaveTextContent('sort: Must be at most 16');
    enter('threads', '16');
    apply();
    expect(saved('quality')).toEqual([8, '8']);
    expect(saved('threads')).toEqual([16, 16]);
    // Untouched parameters stay as they were.
    expect(saved('ratio')).toEqual([0.5, 1]);
  });

  it('goes by the stored values where the catalogue does not know the node', async () => {
    await open([
      node({ id: 'a', type: 'gone', params: { threads: null, files: ['a.fq', 'b.fq'] } }),
      node({ id: 'b', type: 'gone', params: { threads: 4, files: ['a.fq', 'b.fq'] } }),
    ]);
    enter('threads', '8');
    enter('files', '["c.fq"]');
    apply();
    expect(saved('threads')).toEqual([8, 8]);
    expect(saved('files')).toEqual([['c.fq'], ['c.fq']]);
  });

  it('does not offer the inside of a subgraph as a text to edit', async () => {
    const inside = { workflow: { nodes: [], edges: [] }, input_ports: [], output_ports: [] };
    await open([node({ id: 'a', type: 'subgraph', params: inside }), node({ id: 'b', type: 'subgraph', params: inside })]);
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByText('No parameters are common to every selected node.')).toBeInTheDocument());
  });
});
