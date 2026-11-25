import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useRef } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ConfirmDialogHost } from '../components/ui';
import { templateLinkFillsOpenTab, templateReplaceScope, useConfirmTemplateReplace } from '../components/panels/templateReplace';
import { emptyWorkflow } from '../features/workflow/openWorkflow';
import TemplatesPanel from '../components/panels/TemplatesPanel';
import type { TemplateInfo, Workflow } from '../types';

vi.mock('../state/logging', () => ({ logError: vi.fn() }));

const templates = [
  {
    id: 'fastq-qc', name: 'FASTQ QC', description: 'FastQC and MultiQC on raw reads', category: 'Quality Control',
    tags: ['fastq', 'qc'], tools: ['fastqc'], node_count: 3, filename: 'fastq_qc.json',
  },
  {
    id: 'variant-calling', name: 'Variant calling', description: 'Align and call variants', category: 'Genomics',
    tags: ['vcf'], tools: ['bwa', 'bcftools'], node_count: 6, filename: 'variants.json',
  },
];

function workflow(nodeCount: number): Workflow {
  return {
    id: 'wf-open', version: '2.0', app: 'BioNodulo', name: 'My alignment', description: '',
    nodes: Array.from({ length: nodeCount }, (_, i) => ({ id: `n${i}`, type: 'string_primitive', position: [0, 0] as [number, number], params: {} })),
    edges: [], groups: [], outputs: {},
  };
}

/** The gallery wired to the editor's load path: ask first when the load would overwrite work. */
function Gallery({ open, collabSession, hostedEditor, load, onClose }: {
  open: Workflow;
  collabSession: boolean;
  hostedEditor: boolean;
  load: (template: TemplateInfo) => void;
  onClose: () => void;
}) {
  const workflowRef = useRef(open);
  const confirmReplace = useConfirmTemplateReplace({ collabSession, hostedEditor, workflowRef });
  return (
    <>
      <TemplatesPanel
        onClose={onClose}
        onLoadTemplate={async template => {
          if (!await confirmReplace(template)) return false;
          load(template);
          return true;
        }}
      />
      <ConfirmDialogHost />
    </>
  );
}

const flushTimers = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });

async function openGallery(open: Workflow, mode: { collabSession: boolean; hostedEditor: boolean }) {
  const load = vi.fn();
  const onClose = vi.fn();
  render(<Gallery open={open} {...mode} load={load} onClose={onClose} />);
  await waitFor(() => expect(screen.getByText('Variant calling')).toBeInTheDocument());
  await flushTimers();
  return { load, onClose };
}

const HOSTED = { collabSession: false, hostedEditor: true };
const SESSION = { collabSession: true, hostedEditor: false };
const DESKTOP = { collabSession: false, hostedEditor: false };

describe('loading a template over open work', () => {
  beforeEach(async () => {
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      const body = url.endsWith('/api/workflow_templates') ? { templates } : {};
      return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it('asks before Enter replaces a hosted workflow, starting on Cancel', async () => {
    const { load, onClose } = await openGallery(workflow(3), HOSTED);
    expect(screen.getByRole('textbox', { name: 'Search templates' })).toHaveFocus();

    await userEvent.keyboard('fastq{Enter}');

    const dialog = await screen.findByRole('dialog', { name: 'Replace the open workflow?' });
    expect(dialog).toHaveTextContent('Loading "FASTQ QC" replaces "My alignment" and saves over it in your cloud workspace.');
    expect(within(dialog).getByRole('button', { name: 'Cancel' })).toHaveFocus();
    expect(load).not.toHaveBeenCalled();

    // Enter again lands on Cancel, not on a second load.
    await userEvent.keyboard('{Enter}');
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Replace the open workflow?' })).not.toBeInTheDocument());
    expect(load).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
    await flushTimers();
    expect(screen.getByRole('textbox', { name: 'Search templates' })).toHaveFocus();
  });

  it('asks before a click replaces a shared session workflow, and loads once confirmed', async () => {
    const { load, onClose } = await openGallery(workflow(2), SESSION);

    await userEvent.click(screen.getByTitle('Load Variant calling'));

    const dialog = await screen.findByRole('dialog', { name: 'Replace the open workflow?' });
    expect(dialog).toHaveTextContent('Loading "Variant calling" replaces "My alignment" for everyone in this shared session.');
    expect(load).not.toHaveBeenCalled();

    await userEvent.click(within(dialog).getByRole('button', { name: 'Replace workflow' }));

    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(load).toHaveBeenCalledTimes(1);
    expect(load.mock.calls[0][0].name).toBe('Variant calling');
  });

  it('asks once however often the card is clicked while the question is open', async () => {
    const { load } = await openGallery(workflow(1), HOSTED);
    const card = screen.getByTitle('Load FASTQ QC');

    await userEvent.click(card);
    await screen.findByRole('dialog', { name: 'Replace the open workflow?' });
    // The overlay sits over the gallery; a second activation still reaches the card's handler.
    act(() => card.click());
    await flushTimers();

    expect(screen.getAllByRole('dialog', { name: 'Replace the open workflow?' })).toHaveLength(1);
    await userEvent.click(screen.getByRole('button', { name: 'Replace workflow' }));
    await waitFor(() => expect(load).toHaveBeenCalledTimes(1));
    await flushTimers();
    expect(screen.queryByRole('dialog', { name: 'Replace the open workflow?' })).not.toBeInTheDocument();
  });

  it.each([
    ['an empty hosted workflow', workflow(0), HOSTED],
    ['an empty shared session workflow', workflow(0), SESSION],
    ['the desktop editor, which opens a new tab', workflow(4), DESKTOP],
  ])('loads at once into %s', async (_label, open, mode) => {
    const { load, onClose } = await openGallery(open, mode);

    await userEvent.keyboard('{Enter}');

    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(load).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('dialog', { name: 'Replace the open workflow?' })).not.toBeInTheDocument();
  });
});

describe('templateReplaceScope', () => {
  it('names whose copy is overwritten, and nothing when no work is lost', () => {
    expect(templateReplaceScope({ collabSession: true, hostedEditor: true, nodeCount: 2 })).toBe('session');
    expect(templateReplaceScope({ collabSession: false, hostedEditor: true, nodeCount: 2 })).toBe('cloud');
    expect(templateReplaceScope({ collabSession: false, hostedEditor: false, nodeCount: 2 })).toBeNull();
    expect(templateReplaceScope({ collabSession: true, hostedEditor: true, nodeCount: 0 })).toBeNull();
  });
});

describe('a template opened from a link', () => {
  it('fills the open tab only when that tab is blank and untouched', () => {
    expect(templateLinkFillsOpenTab(emptyWorkflow(), false)).toBe(true);
  });

  it('never replaces a tab that holds a workflow, a cloud workflow included, or unsaved work', () => {
    // The hosted editor's last cloud workflow, restored on load.
    expect(templateLinkFillsOpenTab(workflow(3), false)).toBe(false);
    // Blank but with unsaved edits, renamed, described, or still getting its cloud row.
    expect(templateLinkFillsOpenTab(emptyWorkflow(), true)).toBe(false);
    expect(templateLinkFillsOpenTab({ ...emptyWorkflow(), name: 'My alignment' }, false)).toBe(false);
    expect(templateLinkFillsOpenTab({ ...emptyWorkflow(), description: 'Notes for later' }, false)).toBe(false);
    expect(templateLinkFillsOpenTab({ ...emptyWorkflow(), parameters: [{ name: 'sample', type: 'STRING' }] } as Workflow, false)).toBe(false);
    expect(templateLinkFillsOpenTab({ ...emptyWorkflow(), cloudPending: true }, false)).toBe(false);
  });

  it('fills a blank tab that is in a room only while nobody else is in that room', () => {
    expect(templateLinkFillsOpenTab(emptyWorkflow(), false, false)).toBe(true);
    expect(templateLinkFillsOpenTab(emptyWorkflow(), false, true)).toBe(false);
  });
});
