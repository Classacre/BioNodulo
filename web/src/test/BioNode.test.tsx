import { render, screen } from '@testing-library/react';
import { ReactFlowProvider } from '@xyflow/react';
import type { ComponentProps } from 'react';
import { describe, expect, it } from 'vitest';
import BioNode from '../components/canvas/BioNode';
import type { GraphNode } from '../components/canvas/canvasModel';
import { DARK_TEXT_ON_COLOR, textColorOn } from '../utils/typeColors';

function note(collapsed: boolean): GraphNode {
  return {
    id: 'paper-note', type: 'note', category: 'Utility',
    width: 320, height: collapsed ? 32 : 180,
    inputs: [], outputs: [], params: { text: 'Long paper source text' },
    linkedParams: [], meta: null, color: '#64748b', muted: false,
    bypassed: false, collapsed, pinned: false, shape: 'card',
    title: 'Paper summary', visualOnly: true, isSubgraph: false,
  };
}

function renderNode(g: GraphNode) {
  const props = {
    id: g.id, selected: false,
    data: { g, categoryLabel: 'Utility', missingDependency: false, running: false },
  } as unknown as ComponentProps<typeof BioNode>;
  return render(<ReactFlowProvider><BioNode {...props} /></ReactFlowProvider>);
}

const renderNote = (collapsed: boolean) => renderNode(note(collapsed));

describe('note canvas rendering', () => {
  it('keeps long fixed-height note text in an interactive scroll body', () => {
    const { container } = renderNote(false);
    const body = screen.getByText('Long paper source text');
    expect(container.querySelector('.bio-node-note-fixed')).toBeInTheDocument();
    expect(body).toHaveClass('bio-node-note-body', 'nodrag', 'nowheel');
  });

  it('hides the note body when collapsed', () => {
    const { container } = renderNote(true);
    expect(container.querySelector('.bio-node-collapsed')).toBeInTheDocument();
    expect(container.querySelector('.bio-node-note-body')).not.toBeInTheDocument();
    expect(screen.queryByText('Long paper source text')).not.toBeInTheDocument();
  });
});

describe('note header', () => {
  it('has dark text on its amber, and light text on a dark colour a user picked', () => {
    const { container } = renderNode({ ...note(false), color: '#f59e0b' });
    const header = container.querySelector<HTMLElement>('.bio-node-header')!;
    expect(header.style.color).toBe('rgb(2, 6, 23)');
    expect(textColorOn('#f59e0b')).toBe(DARK_TEXT_ON_COLOR);
    container.remove();
    const dark = renderNode({ ...note(false), color: '#1e293b' }).container;
    expect(dark.querySelector<HTMLElement>('.bio-node-header')!.style.color).toBe('rgb(255, 255, 255)');
  });
});

describe('port labels', () => {
  it('read as words; the port keeps its name', () => {
    const tool: GraphNode = {
      ...note(false), id: 'qc', type: 'fastqc', visualOnly: false, height: 0, shape: 'round', title: 'FastQC',
      inputs: [{ name: 'input_fastq', type: 'FASTQ', connected: false }],
      outputs: [{ name: 'qc_report', type: 'HTML', connected: false }],
      meta: { id: 'fastqc', display_name: 'FastQC', category: 'QC', input_types: { required: { input_fastq: { type: 'FASTQ', label: '' } } } },
    };
    const { container } = renderNode(tool);
    expect(Array.from(container.querySelectorAll('.bio-node-port-label')).map(label => label.textContent)).toEqual(['Input FASTQ', 'QC report']);
    expect(container.querySelector('[data-port="in:input_fastq"]')).not.toBeNull();
    expect(container.querySelector('[data-port="out:qc_report"]')).not.toBeNull();
  });
});
