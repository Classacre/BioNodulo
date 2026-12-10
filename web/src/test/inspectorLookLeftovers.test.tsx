// What the live look found in the Inspector: what it says a node needs does not
// contradict itself, type names are written as people write them, and the
// empty texts of its tabs keep the panel's padding.
import { cleanup, render, screen, within } from '@testing-library/react';
import { afterEach, beforeAll, describe, expect, it } from 'vitest';
import { typeInWords } from '../components/canvas/CanvasTooltip';
import InspectorInfo from '../features/inspector/InspectorInfo';
import i18n, { setLanguage } from '../i18n';
import type { NodeMetadata, ResolveReport, WorkflowNode } from '../types';

beforeAll(async () => { await setLanguage('en'); });
afterEach(cleanup);

const node: WorkflowNode = { id: 'tax', type: 'mmseqs2_taxonomy', position: [0, 0], params: {} };
const meta = {
  id: 'mmseqs2_taxonomy', display_name: 'MMseqs2 Taxonomy', category: 'taxonomy',
  requires_external_tools: ['mmseqs'], required_conda_packages: ['mmseqs2'],
} as NodeMetadata;
const report = (missing: string[]): ResolveReport => ({
  missing_nodes: [],
  missing_executables: missing.map(name => ({ name, conda_package: 'mmseqs2', node_types: ['mmseqs2_taxonomy'], message: '' })),
  missing_packages: [], missing_r_packages: [], required_packages: [], env_id: '', env_ready: true,
  installable: true, errors: [], has_issues: missing.length > 0, summary: '',
});

function needs(): string[] {
  const list = screen.getByRole('heading', { name: 'Needs' }).parentElement!.querySelector('ul')!;
  return within(list).getAllByRole('listitem').map(item => item.textContent ?? '');
}

describe('what the Info tab says a node needs', () => {
  it('says the package that brings a missing program is missing too', () => {
    render(<InspectorInfo node={node} meta={meta} resolveReport={report(['mmseqs'])} />);
    expect(needs()).toEqual(['mmseqsprogramNot installed', 'mmseqs2packageNot installed']);
  });

  it('says both are there when the program is', () => {
    render(<InspectorInfo node={node} meta={meta} resolveReport={report([])} />);
    expect(needs()).toEqual(['mmseqsprogramInstalled', 'mmseqs2packageInstalled']);
  });
});

describe('type names', () => {
  it('write file formats in capitals, as TSV and HTML are', () => {
    const t = i18n.t.bind(i18n);
    expect(['TXT', 'TSV', 'HTML', 'VCF_GZ', 'BIGWIG', 'FASTQ_LIST'].map(type => typeInWords(type, t)))
      .toEqual(['TXT', 'TSV', 'HTML', 'VCF GZ', 'BigWig', 'FASTQ list']);
  });
});
