import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { TemplateInfo } from '../types';

vi.mock('../state/logging', () => ({ logError: vi.fn() }));

const templates = [
  {
    id: 'rna-qc', name: 'RNA QC', description: 'Quality control for RNA-seq reads', category: 'RNA-Seq',
    tags: ['qc'], tools: ['fastqc', 'multiqc'], node_count: 4, filename: 'rna_qc.json', thumbnail_url: '/t/rna.png',
  },
  {
    id: 'fastq-qc', name: 'FASTQ QC', description: 'FastQC and MultiQC on raw reads', category: 'Quality Control',
    tags: ['fastq', 'qc'], tools: ['fastqc'], node_count: 3, filename: 'fastq_qc.json', thumbnail_url: '/t/fastq.png',
  },
  {
    id: 'variant-calling', name: 'Variant calling', description: 'Align and call variants', category: 'Genomics',
    tags: ['vcf'], tools: ['bwa', 'bcftools'], node_count: 6, filename: 'variants.json', thumbnail_url: '/t/vc.png',
  },
];

/** Holds the answer of the template list back until it is let go. */
let listHeld: Promise<void> | null = null;

const flushFocusTimers = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });

describe('Templates gallery keyboard flow', () => {
  beforeEach(async () => {
    const { setLanguage } = await import('../i18n');
    await setLanguage('en');
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/api/workflow_templates')) await listHeld;
      const body = url.endsWith('/api/workflow_templates') ? { templates } : {};
      return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
    });
  });

  afterEach(() => {
    listHeld = null;
    vi.restoreAllMocks();
    localStorage.clear();
  });

  async function openGallery(onLoadTemplate: (template: TemplateInfo) => void, onClose = vi.fn()) {
    const { default: TemplatesPanel } = await import('../components/panels/TemplatesPanel');
    render(<TemplatesPanel onClose={onClose} onLoadTemplate={onLoadTemplate} />);
    await waitFor(() => expect(screen.getByText('Variant calling')).toBeInTheDocument());
    await flushFocusTimers();
    return onClose;
  }

  it('opens with the caret in the search field, so a typed space never closes it', async () => {
    const onClose = await openGallery(vi.fn());
    const search = screen.getByRole('textbox', { name: 'Search templates' });

    expect(search).toHaveFocus();
    await userEvent.keyboard('fastq qc');

    expect(search).toHaveValue('fastq qc');
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByText('FASTQ QC')).toBeInTheDocument();
    expect(screen.queryByText('Variant calling')).not.toBeInTheDocument();
  });

  it('loads the first card of the current order on Enter', async () => {
    const onLoadTemplate = vi.fn();
    const onClose = await openGallery(onLoadTemplate);
    const firstCardName = screen.getAllByRole('heading', { level: 4 })[0].textContent;

    await userEvent.keyboard('{Enter}');

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(onLoadTemplate).toHaveBeenCalledTimes(1);
    expect(onLoadTemplate.mock.calls[0][0].name).toBe(firstCardName);
  });

  it('does nothing on Enter when no template matches', async () => {
    const onLoadTemplate = vi.fn();
    await openGallery(onLoadTemplate);

    await userEvent.keyboard('zzzz-no-match{Enter}');

    expect(screen.getByText('No templates match your search.')).toBeInTheDocument();
    expect(onLoadTemplate).not.toHaveBeenCalled();
  });

  describe('while the list is still loading', () => {
    /** The open gallery with its search focused, and what lets the list arrive. */
    async function openWaiting(answer: (template: TemplateInfo) => void | boolean = () => undefined) {
      let arrive = () => {};
      listHeld = new Promise(resolve => { arrive = resolve; });
      const { default: TemplatesPanel } = await import('../components/panels/TemplatesPanel');
      const onLoadTemplate = vi.fn(answer);
      const onClose = vi.fn();
      const { unmount } = render(<TemplatesPanel onClose={onClose} onLoadTemplate={onLoadTemplate} />);
      await flushFocusTimers();
      const search = screen.getByRole('textbox', { name: 'Search templates' });
      expect(search).toHaveFocus();
      return {
        onLoadTemplate, onClose, unmount, search,
        listArrives: async () => {
          arrive();
          await waitFor(() => expect(screen.queryByText('Loading templates')).not.toBeInTheDocument());
          await flushFocusTimers();
        },
      };
    }

    it('keeps an Enter, and loads the first match once the list is there', async () => {
      const { onLoadTemplate, onClose, listArrives } = await openWaiting();
      await userEvent.keyboard('fastq qc{Enter}');
      expect(onLoadTemplate).not.toHaveBeenCalled();
      await listArrives();
      expect(onLoadTemplate.mock.calls.map(([template]) => template.name)).toEqual(['FASTQ QC']);
      expect(onClose).toHaveBeenCalledTimes(1);
    });

    it('acts on it once: a person who keeps the open workflow is not asked again', async () => {
      const { onLoadTemplate, onClose, listArrives } = await openWaiting(() => false);
      await userEvent.keyboard('qc{Enter}{Enter}');
      await listArrives();
      await userEvent.keyboard('{Backspace}');
      await flushFocusTimers();
      expect(onLoadTemplate).toHaveBeenCalledTimes(1);
      expect(onClose).not.toHaveBeenCalled();
    });

    it.each([
      ['the text changes', async () => { await userEvent.keyboard('{Backspace}'); }],
      ['the focus leaves the search', async () => { act(() => screen.getByRole('combobox').focus()); }],
    ])('forgets it when %s', async (_name, change) => {
      const { onLoadTemplate, listArrives } = await openWaiting();
      await userEvent.keyboard('fastq qc{Enter}');
      await change();
      await listArrives();
      expect(onLoadTemplate).not.toHaveBeenCalled();
    });

    it('forgets it when the dialog closes, when nothing matches, and when no text was typed', async () => {
      const closed = await openWaiting();
      await userEvent.keyboard('fastq qc{Enter}');
      closed.unmount();
      await closed.listArrives();
      expect(closed.onLoadTemplate).not.toHaveBeenCalled();
      for (const keys of ['zzzz-no-match{Enter}', '{Enter}']) {
        const gallery = await openWaiting();
        await userEvent.keyboard(keys);
        await gallery.listArrives();
        await userEvent.clear(gallery.search);
        await flushFocusTimers();
        expect(gallery.onLoadTemplate).not.toHaveBeenCalled();
        gallery.unmount();
      }
    });
  });

  it('shows no score badge or rank number on the cards', async () => {
    await openGallery(vi.fn());

    expect(document.querySelector('.template-rank-badge')).toBeNull();
    expect(screen.queryByText(/^#\d+$/)).not.toBeInTheDocument();
  });
});
