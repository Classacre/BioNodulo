import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { ObjectInfo, Workflow, WorkflowNode } from '../types';

function node(partial: Partial<WorkflowNode> & Pick<WorkflowNode, 'id' | 'type'>): WorkflowNode {
  return {
    id: partial.id,
    type: partial.type,
    position: partial.position ?? [0, 0],
    params: partial.params ?? {},
    node_info: partial.node_info,
    parentId: partial.parentId,
    ui: partial.ui,
  };
}

function workflow(partial: Partial<Workflow>): Workflow {
  return {
    version: '1.0',
    app: 'BioNodulo',
    name: partial.name ?? 'Test workflow',
    description: partial.description ?? '',
    nodes: partial.nodes ?? [],
    edges: partial.edges ?? [],
    groups: partial.groups ?? [],
    outputs: partial.outputs ?? {},
    environment: partial.environment,
    dependencies: partial.dependencies,
    parameters: partial.parameters,
  };
}

describe('WorkflowDoctorModal i18n', () => {
  it('renders empty-workflow findings from the active locale', async () => {
    const { default: WorkflowDoctorModal } = await import('../components/modals/WorkflowDoctorModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <WorkflowDoctorModal
        workflow={workflow({})}
        objectInfo={{}}
        onClose={() => undefined}
        onJumpToNode={() => undefined}
      />,
    );

    expect(screen.getByRole('dialog', { name: 'Doctor de flujo de trabajo' })).toBeInTheDocument();
    expect(screen.queryByRole('dialog', { name: 'Doctor de workflow' })).not.toBeInTheDocument();
    expect(screen.getByText('1 info')).toBeInTheDocument();
    expect(screen.getByText('El flujo de trabajo está vacío')).toBeInTheDocument();
    expect(screen.queryByText('El workflow esta vacio')).not.toBeInTheDocument();
    expect(screen.getByText('Suelta una plantilla, arrastra un archivo desde Archivos o abre Nodos para empezar.')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: 'Cerrar' }).length).toBeGreaterThan(0);
  });

  it('renders the healthy state from the active locale', async () => {
    const { default: WorkflowDoctorModal } = await import('../components/modals/WorkflowDoctorModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <WorkflowDoctorModal
        workflow={workflow({
          nodes: [node({ id: 'out', type: 'output_node' })],
        })}
        objectInfo={{
          output_node: {
            id: 'output_node',
            display_name: 'Output',
            category: 'IO',
            output_node: true,
          },
        }}
        onClose={() => undefined}
        onJumpToNode={() => undefined}
      />,
    );

    expect(screen.getByText('El flujo de trabajo se ve correcto')).toBeInTheDocument();
    expect(screen.queryByText('El workflow se ve correcto')).not.toBeInTheDocument();
    expect(screen.getByText('No se encontraron incidencias. Todo está conectado.')).toBeInTheDocument();
  });

  it('renders node diagnostics and jump action from the active locale', async () => {
    const { default: WorkflowDoctorModal } = await import('../components/modals/WorkflowDoctorModal');
    const { setLanguage } = await import('../i18n');
    const onJumpToNode = vi.fn();

    await setLanguage('es');

    const objectInfo: ObjectInfo = {
      bwa_align: {
        id: 'bwa_align',
        display_name: 'BWA align',
        category: 'Alignment',
        input_types: { required: { reads: { type: 'FASTQ' } } },
        return_types: ['BAM'],
        requires_external_tools: ['bwa', 'samtools'],
      },
      multiqc: {
        id: 'multiqc',
        display_name: 'MultiQC',
        category: 'QC',
        output_node: true,
      },
    };

    render(
      <WorkflowDoctorModal
        workflow={workflow({
          nodes: [
            node({ id: 'align', type: 'bwa_align', ui: { title: 'Alinear reads' } }),
            node({ id: 'report', type: 'multiqc' }),
          ],
        })}
        objectInfo={objectInfo}
        onClose={() => undefined}
        onJumpToNode={onJumpToNode}
      />,
    );

    expect(screen.getByText('1 error')).toBeInTheDocument();
    expect(screen.getByText('2 advertencias')).toBeInTheDocument();
    expect(screen.getByText('1 info')).toBeInTheDocument();
    // The input is named by its label, as the node shows it.
    expect(screen.getByText('Alinear reads: la entrada obligatoria "Reads" no está definida')).toBeInTheDocument();
    expect(screen.getByText('Conecta una salida anterior o define un valor predeterminado en el editor del nodo.')).toBeInTheDocument();
    expect(screen.getByText('Alinear reads tiene salidas sin usar')).toBeInTheDocument();
    expect(screen.getByText('Conecta a un nodo posterior o elimina si es intencional.')).toBeInTheDocument();
    expect(screen.getByText('Alinear reads requiere: bwa, samtools')).toBeInTheDocument();
    expect(screen.getByText('No hay conexiones entre nodos')).toBeInTheDocument();
    expect(screen.getByText('Conecta salidas con entradas arrastrando entre puertos.')).toBeInTheDocument();

    fireEvent.click(screen.getAllByRole('button', { name: 'Ir' })[0]);

    expect(onJumpToNode).toHaveBeenCalledWith({ nodeId: 'align', path: undefined });
  });

  it('leaves frames, notes and subgraph nodes out, checks inside a subgraph, and counts a default as set', async () => {
    const { default: WorkflowDoctorModal } = await import('../components/modals/WorkflowDoctorModal');
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    const onJumpToNode = vi.fn();
    const objectInfo: ObjectInfo = {
      fastp: {
        id: 'fastp', display_name: 'fastp', category: 'QC', output_node: true,
        input_types: { required: { reads: { type: 'FASTQ' }, threads: { type: 'INT', default: 3 } } },
      },
    };
    const inner = { nodes: [node({ id: 'trim', type: 'fastp' })], edges: [] };

    render(
      <WorkflowDoctorModal
        workflow={workflow({
          nodes: [
            node({ id: 'frame', type: 'group', params: { title: 'Phase 1' } }),
            node({ id: 'note', type: 'note', params: { text: 'Read me' } }),
            node({ id: 'sub', type: 'subgraph', ui: { title: 'Trimming' }, params: { workflow: inner, input_ports: [], output_ports: [] } }),
          ],
        })}
        objectInfo={objectInfo}
        onClose={() => undefined}
        onJumpToNode={onJumpToNode}
      />,
    );

    expect(screen.queryByText(/unknown node type/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Threads/)).not.toBeInTheDocument();
    expect(screen.getByText('1 error')).toBeInTheDocument();
    expect(screen.getByText('fastp: required input "Reads" is unset')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Jump' }));
    // A node inside a subgraph is reached at its own level, with the path of subgraphs that hold it.
    expect(onJumpToNode).toHaveBeenCalledWith({ nodeId: 'trim', path: ['sub'] });
  });

  it('reports unknown workflow parameter references in node parameters', async () => {
    const { default: WorkflowDoctorModal } = await import('../components/modals/WorkflowDoctorModal');

    render(
      <WorkflowDoctorModal
        workflow={workflow({
          nodes: [
            node({
              id: 'input',
              type: 'input_fastq',
              ui: { title: 'FASTQ input' },
              params: {
                reads: 'sample-{{sample_typo}}.fastq.gz',
                template: 'local {{sample}} placeholder',
              },
            }),
          ],
          parameters: [{ name: 'sample_id', type: 'STRING' }],
        })}
        objectInfo={{
          input_fastq: {
            id: 'input_fastq',
            display_name: 'FASTQ input',
            category: 'Input',
            input_types: { required: { reads: { type: 'FASTQ' } } },
            output_node: true,
          },
        }}
        onClose={() => undefined}
        onJumpToNode={() => undefined}
      />,
    );

    expect(screen.getByText('1 error')).toBeInTheDocument();
    expect(screen.getByText('FASTQ input references unknown workflow parameter "sample_typo" in params.reads')).toBeInTheDocument();
    expect(screen.getByText('Declare this workflow parameter or update the placeholder name before running.')).toBeInTheDocument();
    expect(screen.queryByText(/sample" in params.template/)).not.toBeInTheDocument();
  });

  it('reports duplicate nodes, dangling edges, and unknown node types', async () => {
    const { default: WorkflowDoctorModal } = await import('../components/modals/WorkflowDoctorModal');

    render(
      <WorkflowDoctorModal
        workflow={workflow({
          nodes: [
            node({ id: 'dup', type: 'known_node', ui: { title: 'First duplicate' } }),
            node({ id: 'dup', type: 'known_node', ui: { title: 'Second duplicate' } }),
            node({ id: 'unknown', type: 'missing_node_type' }),
          ],
          edges: [
            {
              id: 'dangling-source',
              from: { node: 'ghost-source', output: 'out' },
              to: { node: 'dup', input: 'in' },
            },
            {
              id: 'dangling-target',
              from: { node: 'dup', output: 'out' },
              to: { node: 'ghost-target', input: 'in' },
            },
          ],
        })}
        objectInfo={{
          known_node: {
            id: 'known_node',
            display_name: 'Known node',
            category: 'Utility',
            output_node: true,
          },
        }}
        onClose={() => undefined}
        onJumpToNode={() => undefined}
      />,
    );

    expect(screen.getByText('4 errors')).toBeInTheDocument();
    expect(screen.getByText('Duplicate node id "dup"')).toBeInTheDocument();
    expect(screen.getByText('Node IDs must be unique before the workflow can be run reliably.')).toBeInTheDocument();
    expect(screen.getByText('Unknown node type "missing_node_type"')).toBeInTheDocument();
    expect(screen.getByText('Install the node package or replace this node with a registered type.')).toBeInTheDocument();
    expect(screen.getByText('Edge "dangling-source" references missing source node "ghost-source"')).toBeInTheDocument();
    expect(screen.getByText('Edge "dangling-target" references missing target node "ghost-target"')).toBeInTheDocument();
    expect(screen.getAllByText('Remove the stale connection or reconnect it to an existing node.')).toHaveLength(2);
  });
});
