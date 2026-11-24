import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const loggingMock = vi.hoisted(() => ({
  logError: vi.fn(),
}));

const localTemplateMocks = vi.hoisted(() => ({
  listLocalTemplates: vi.fn(),
}));

vi.mock('../state/logging', () => loggingMock);
vi.mock('../localTemplates', () => localTemplateMocks);

let templatesPayload: { templates: Record<string, unknown>[] };

const defaultTemplatesPayload = {
  templates: [
    {
      id: 'rna-qc',
      name: 'RNA QC',
      description: 'Quality control for RNA-seq reads',
      category: 'RNA-Seq',
      tags: ['qc', 'rna'],
      tools: ['fastqc', 'multiqc'],
      node_count: 4,
      filename: 'rna_qc.json',
      preview_steps: ['fastqc', 'multiqc'],
    },
  ],
};

describe('TemplatesPanel i18n', () => {
  let fetchSpy: ReturnType<typeof vi.spyOn>;
  let originalLocalStorage: Storage;

  beforeEach(() => {
    templatesPayload = {
      templates: defaultTemplatesPayload.templates.map(template => ({ ...template })),
    };
    loggingMock.logError.mockReset();
    localTemplateMocks.listLocalTemplates.mockReset();
    localTemplateMocks.listLocalTemplates.mockResolvedValue([
      {
        id: 'local-fallback',
        name: 'Local fallback',
        description: 'Bundled fallback template',
        category: 'Quality Control',
        tags: ['local'],
        tools: ['fastqc'],
        node_count: 1,
        filename: 'local_fallback.json',
        preview_steps: ['fastqc'],
      },
    ]);
    originalLocalStorage = window.localStorage;
    fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/api/workflow_templates')) {
        return new Response(JSON.stringify(templatesPayload), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response('{}', {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });
  });

  afterEach(() => {
    Object.defineProperty(window, 'localStorage', {
      configurable: true,
      value: originalLocalStorage,
    });
    fetchSpy.mockRestore();
  });

  it('renders search, sort, and card labels from the active locale', async () => {
    const { default: TemplatesPanel } = await import('../components/panels/TemplatesPanel');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <TemplatesPanel
        onClose={() => undefined}
        onLoadTemplate={() => undefined}
      />,
    );

    await waitFor(() => expect(screen.getByText('RNA QC')).toBeInTheDocument());

    expect(screen.getByRole('dialog', { name: 'Plantillas' })).toBeInTheDocument();
    expect(screen.queryByTitle('Guardar flujo de trabajo como plantilla')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Guardar$/ })).not.toBeInTheDocument();

    expect(screen.getByPlaceholderText('Buscar plantillas...')).toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: 'Buscar plantillas' })).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: 'Ordenar plantillas' })).toHaveDisplayValue('Mejor coincidencia');
    expect(screen.getByText('1 de 1 plantillas')).toBeInTheDocument();
    expect(screen.getByTitle('Cargar RNA QC')).toBeInTheDocument();
    expect(document.querySelector('.template-rank-badge')).toBeNull();
    expect(screen.getByLabelText('Pasos de vista previa del flujo de trabajo')).toBeInTheDocument();
    expect(screen.queryByLabelText('Pasos de vista previa del workflow')).not.toBeInTheDocument();
    expect(screen.getByText('4 nodos')).toBeInTheDocument();

    fireEvent.change(screen.getByRole('textbox', { name: 'Buscar plantillas' }), {
      target: { value: 'zz' },
    });

    expect(screen.getByText('Clasificado por coincidencia difusa')).toBeInTheDocument();
    expect(screen.getByText('Ninguna plantilla coincide con tu búsqueda.')).toBeInTheDocument();
  });

  it('localizes the uncategorized template fallback without changing category filtering', async () => {
    const { default: TemplatesPanel } = await import('../components/panels/TemplatesPanel');
    const { setLanguage } = await import('../i18n');

    templatesPayload = {
      templates: [
        {
          id: 'uncategorized',
          name: 'Uncategorized template',
          description: '',
          tags: [],
          tools: [],
          node_count: 1,
          filename: 'uncategorized.json',
          preview_steps: [],
        },
      ],
    };

    await setLanguage('es');

    render(
      <TemplatesPanel
        onClose={() => undefined}
        onLoadTemplate={() => undefined}
      />,
    );

    await waitFor(() => expect(screen.getByText('Uncategorized template')).toBeInTheDocument());

    expect(screen.getByRole('button', { name: 'Otro' })).toHaveAttribute('title', 'Mostrar plantillas de Otro');
    expect(screen.getByText('Plantilla de flujo de trabajo de Otro')).toBeInTheDocument();
    expect(screen.queryByText('Plantilla de workflow de Otro')).not.toBeInTheDocument();
    expect(screen.queryByText('Other')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Otro' }));

    expect(screen.getByText('Uncategorized template')).toBeInTheDocument();
    expect(screen.getByText('1 de 1 plantillas')).toBeInTheDocument();
  });

  it('localizes template preview-step summaries from the active locale', async () => {
    const { default: TemplatesPanel } = await import('../components/panels/TemplatesPanel');
    const { setLanguage } = await import('../i18n');

    templatesPayload = {
      templates: [
        {
          id: 'step-summary',
          name: 'Step summary template',
          description: '',
          category: 'RNA-Seq',
          tags: [],
          tools: [],
          node_count: 2,
          filename: 'step_summary.json',
          preview_steps: ['fastqc', 'multiqc'],
        },
      ],
    };

    await setLanguage('es');

    render(
      <TemplatesPanel
        onClose={() => undefined}
        onLoadTemplate={() => undefined}
      />,
    );

    await waitFor(() => expect(screen.getByText('Step summary template')).toBeInTheDocument());

    expect(screen.getByText('Flujo de trabajo de RNA-Seq: fastqc -> multiqc')).toBeInTheDocument();
    expect(screen.queryByText('Workflow de RNA-Seq: fastqc -> multiqc')).not.toBeInTheDocument();
  });

  it('localizes known template category labels from the active locale', async () => {
    const { default: TemplatesPanel } = await import('../components/panels/TemplatesPanel');
    const { setLanguage } = await import('../i18n');

    templatesPayload = {
      templates: [
        {
          id: 'qc-template',
          name: 'QC template',
          description: '',
          category: 'Quality Control',
          tags: [],
          tools: [],
          node_count: 2,
          filename: 'qc_template.json',
          preview_steps: ['fastqc', 'multiqc'],
        },
      ],
    };

    await setLanguage('es');

    render(
      <TemplatesPanel
        onClose={() => undefined}
        onLoadTemplate={() => undefined}
      />,
    );

    await waitFor(() => expect(screen.getByText('QC template')).toBeInTheDocument());

    expect(screen.getByRole('button', { name: 'Control de calidad' })).toHaveAttribute(
      'title',
      'Mostrar plantillas de Control de calidad',
    );
    expect(screen.queryByRole('button', { name: 'Quality Control' })).not.toBeInTheDocument();
    expect(screen.getByText('Flujo de trabajo de Control de calidad: fastqc -> multiqc')).toBeInTheDocument();
  });

  it('logs remote template load failures while preserving the local fallback', async () => {
    const { default: TemplatesPanel } = await import('../components/panels/TemplatesPanel');
    const loadError = new Error('template index unavailable');
    fetchSpy.mockRejectedValueOnce(loadError);

    render(
      <TemplatesPanel
        onClose={() => undefined}
        onLoadTemplate={() => undefined}
      />,
    );

    await waitFor(() => expect(screen.getByText('Local fallback')).toBeInTheDocument());
    expect(localTemplateMocks.listLocalTemplates).toHaveBeenCalledTimes(1);
    expect(loggingMock.logError).toHaveBeenCalledWith('templates.load', loadError);
  });

  it('localizes remote template load failures when no local fallback exists', async () => {
    const { default: TemplatesPanel } = await import('../components/panels/TemplatesPanel');
    const { setLanguage } = await import('../i18n');
    const loadError = new Error('template index unavailable');

    await setLanguage('es');
    localTemplateMocks.listLocalTemplates.mockResolvedValueOnce([]);
    fetchSpy.mockRejectedValueOnce(loadError);

    render(
      <TemplatesPanel
        onClose={() => undefined}
        onLoadTemplate={() => undefined}
      />,
    );

    expect(await screen.findByText('Error: No se pudieron cargar las plantillas')).toBeInTheDocument();
    expect(screen.queryByText(/template index unavailable/)).not.toBeInTheDocument();
    expect(localTemplateMocks.listLocalTemplates).toHaveBeenCalledTimes(1);
    expect(loggingMock.logError).toHaveBeenCalledWith('templates.load', loadError);
  });

  it('logs template card load failures without closing the panel', async () => {
    const { default: TemplatesPanel } = await import('../components/panels/TemplatesPanel');
    const loadError = new Error('template load unavailable');
    const onClose = vi.fn();
    const onLoadTemplate = vi.fn().mockRejectedValue(loadError);

    render(
      <TemplatesPanel
        onClose={onClose}
        onLoadTemplate={onLoadTemplate}
      />,
    );

    await waitFor(() => expect(screen.getByText('RNA QC')).toBeInTheDocument());

    fireEvent.click(screen.getByTitle('Load RNA QC'));

    await waitFor(() => expect(onLoadTemplate).toHaveBeenCalledWith(expect.objectContaining({ id: 'rna-qc' })));
    await waitFor(() => expect(loggingMock.logError).toHaveBeenCalledWith('templates.loadTemplate', loadError));
    expect(onClose).not.toHaveBeenCalled();
  });

  it('matches a short search on the word, not on a letter off inside long descriptions, and ranks name and tag matches first', async () => {
    const { default: TemplatesPanel } = await import('../components/panels/TemplatesPanel');
    const make = (id: string, name: string, extra: Record<string, unknown> = {}) => ({
      id, name, description: '', category: 'Other', tags: [], tools: [], node_count: 3, filename: `${id}.json`, preview_steps: [], ...extra,
    });
    templatesPayload = {
      templates: [
        make('crispr', 'CRISPR Editing', { description: 'Guide RNA design and off-target screening for a genome editing campaign' }),
        make('strings', 'String basics', { description: 'Learn to transform and rank a few strings, then plan a trip across the range of a column' }),
        make('de', 'Differential Expression', { category: 'Statistics', tags: ['rna-seq'] }),
        make('rnaseq', 'RNA-Seq Pipeline', { description: 'Reads to counts' }),
        make('assembly', 'Genome Assembly', { description: 'De novo assembly with a transient network of graph reads and a final scaffold' }),
      ],
    };
    render(<TemplatesPanel onClose={() => undefined} onLoadTemplate={() => undefined} />);
    await waitFor(() => expect(screen.getByText('RNA-Seq Pipeline')).toBeInTheDocument());

    fireEvent.change(screen.getByRole('textbox', { name: 'Search templates' }), { target: { value: 'rna' } });

    // The name first, then the tag, then the template that only mentions it; the descriptions that
    // merely contain letters like "rn" or "na" are not matches at all.
    const shown = [...document.querySelectorAll('.template-card-open')].map(button => button.textContent);
    expect(shown).toEqual(['RNA-Seq Pipeline', 'Differential Expression', 'CRISPR Editing']);
    expect(screen.getByText('3 of 5 templates')).toBeInTheDocument();
  });

  describe('what each template needs', () => {
    const catalog = {
      string_primitive: { id: 'string_primitive', display_name: 'String', category: 'utility', requires_external_tools: [] },
      fastqc: { id: 'fastqc', display_name: 'FastQC', category: 'qc', requires_external_tools: ['fastqc'] },
      multiqc: { id: 'multiqc', display_name: 'MultiQC', category: 'qc', requires_external_tools: ['multiqc'] },
      bp_blast: { id: 'bp_blast', display_name: 'BLAST Search', category: 'alignment', requires_external_tools: [] },
    };

    beforeEach(() => {
      templatesPayload = {
        templates: [
          { ...defaultTemplatesPayload.templates[0] },
          {
            id: 'strings', name: 'String basics', description: 'Built-in string steps', category: 'Utility',
            tags: ['bp_blast', 'text_tools'], tools: ['string_primitive'], node_count: 2, filename: 'strings.json',
          },
        ],
      };
    });

    async function renderGallery(objectInfo?: Record<string, unknown>) {
      const { default: TemplatesPanel } = await import('../components/panels/TemplatesPanel');
      const { setLanguage } = await import('../i18n');
      await setLanguage('en');
      const onLoadTemplate = vi.fn();
      render(<TemplatesPanel onClose={() => undefined} onLoadTemplate={onLoadTemplate} objectInfo={objectInfo as never} />);
      await waitFor(() => expect(screen.getByText('String basics')).toBeInTheDocument());
      return onLoadTemplate;
    }

    const cardNames = (container: ParentNode) =>
      [...container.querySelectorAll('.template-card-open')].map(button => button.textContent);

    it('lists the templates that need no tool first, under Start here, and says what the others need', async () => {
      await renderGallery(catalog);
      const startHere = screen.getByRole('region', { name: 'Start here' });
      const needsTools = screen.getByRole('region', { name: 'Needs tools' });
      expect(cardNames(startHere)).toEqual(['String basics']);
      expect(cardNames(needsTools)).toEqual(['RNA QC']);
      expect(startHere.compareDocumentPosition(needsTools) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
      expect(startHere.querySelector('.template-needs')).toHaveTextContent('Built-in nodes only');
      expect(needsTools.querySelector('.template-needs')).toHaveTextContent('Needs fastqc, multiqc');
    });

    it('shows tags by name, not by node id', async () => {
      await renderGallery(catalog);
      const tags = [...screen.getByRole('region', { name: 'Start here' }).querySelectorAll('.template-tag:not(.template-tag-muted)')];
      expect(tags.map(tag => tag.textContent)).toEqual(['BLAST Search', 'text tools']);
    });

    it('drops the headings for a search or another order, and loads the first card shown on Enter', async () => {
      const onLoadTemplate = await renderGallery(catalog);
      fireEvent.change(screen.getByRole('textbox', { name: 'Search templates' }), { target: { value: 'qc' } });
      expect(screen.queryByRole('region', { name: 'Start here' })).not.toBeInTheDocument();
      fireEvent.change(screen.getByRole('textbox', { name: 'Search templates' }), { target: { value: '' } });
      fireEvent.keyDown(screen.getByRole('textbox', { name: 'Search templates' }), { key: 'Enter' });
      await waitFor(() => expect(onLoadTemplate).toHaveBeenCalledWith(expect.objectContaining({ id: 'strings' })));
      fireEvent.change(screen.getByRole('combobox', { name: 'Sort templates' }), { target: { value: 'name' } });
      expect(screen.queryByRole('region', { name: 'Needs tools' })).not.toBeInTheDocument();
    });

    it('says nothing about needs until the catalogue has loaded', async () => {
      await renderGallery();
      expect(document.querySelector('.template-needs')).toBeNull();
      expect(screen.queryByRole('region', { name: 'Start here' })).not.toBeInTheDocument();
    });

    it('makes each card an article whose one button loads it', async () => {
      const onLoadTemplate = await renderGallery(catalog);
      const card = screen.getByText('String basics').closest('article')!;
      expect(card).toHaveClass('template-card');
      expect(card.querySelectorAll('button, a, input, select')).toHaveLength(1);
      fireEvent.click(screen.getByRole('button', { name: 'String basics' }));
      await waitFor(() => expect(onLoadTemplate).toHaveBeenCalledWith(expect.objectContaining({ id: 'strings' })));
    });
  });
});
