import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import { getDefaultStore } from 'jotai';
import { cloudConfigAtom, type CloudConfig } from '../state/appAtoms';
import { rememberRecentWorkflow } from '../state/recentWorkflows';
import { resolveBrowserStorageScope } from '../utils/browserStorageScope';
import { installTestCommands } from './helpers/commands';

const loggingMock = vi.hoisted(() => ({
  logError: vi.fn(),
}));

vi.mock('../state/logging', () => loggingMock);

describe('GettingStartedModal i18n', () => {
  beforeEach(() => {
    getDefaultStore().set(cloudConfigAtom, { editorMode: false, cloudMode: false } as CloudConfig);
    loggingMock.logError.mockReset();
  });

  afterEach(() => {
    getDefaultStore().set(cloudConfigAtom, null);
    vi.unstubAllGlobals();
  });

  it('replaces recent names and previews immediately on team, account, and guest transitions', async () => {
    const { default: GettingStartedModal } = await import('../components/modals/GettingStartedModal');
    const store = getDefaultStore();
    const a = { editorMode: true, cloudMode: true, user: { id: 'a' }, team: { id: 'a' } } as CloudConfig;
    const b = { ...a, team: { id: 'b' } } as CloudConfig;
    rememberRecentWorkflow({ id: 'same', name: 'A private graph', source: 'import', thumbnailUrl: 'data:image/svg+xml,A' }, resolveBrowserStorageScope(a));
    rememberRecentWorkflow({ id: 'same', name: 'B private graph', source: 'import' }, resolveBrowserStorageScope(b));
    rememberRecentWorkflow({ id: 'legacy', name: 'Legacy desktop graph', source: 'import' });
    store.set(cloudConfigAtom, a);
    render(<GettingStartedModal onClose={() => undefined} onOpenRecent={() => undefined} />);
    expect(screen.getByText('A private graph')).toBeInTheDocument();
    act(() => store.set(cloudConfigAtom, b));
    expect(screen.queryByText('A private graph')).not.toBeInTheDocument();
    expect(screen.getByText('B private graph')).toBeInTheDocument();
    act(() => store.set(cloudConfigAtom, { ...b, user: { id: 'other' } } as CloudConfig));
    expect(screen.queryByText('B private graph')).not.toBeInTheDocument();
    act(() => store.set(cloudConfigAtom, { editorMode: true, user: null, team: null } as CloudConfig));
    expect(screen.queryByText('Legacy desktop graph')).not.toBeInTheDocument();
  });

  it('renders the getting-started shell and welcome intro from the active locale', async () => {
    const { default: GettingStartedModal } = await import('../components/modals/GettingStartedModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <GettingStartedModal
        onClose={() => undefined}
      />,
    );

    expect(screen.getByRole('dialog', { name: 'Primeros pasos' })).toBeInTheDocument();
    // The build's version, not a literal — "v2" stayed frozen across every
    // release and made a current build look years out of date.
    expect(screen.getByText(`BioNodulo ${__APP_VERSION__}`)).toBeInTheDocument();
    expect(__APP_VERSION__).toMatch(/^\d+\.\d+\.\d+/);
    expect(screen.getByRole('combobox', { name: 'Idioma' })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'English' })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'Español' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Bienvenida' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Novedades' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Recursos' })).toBeInTheDocument();
    expect(screen.getByText(/constructor visual de flujos de trabajo para bioinformática/)).toBeInTheDocument();
    expect(screen.queryByText(/constructor visual de workflows para bioinformática/)).not.toBeInTheDocument();
    expect(screen.getByText(/Crea, ejecuta y comparte pipelines reproducibles/)).toBeInTheDocument();
    // The dialog shows once; a "hide on startup" box described nothing real.
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Cerrar' })).toBeInTheDocument();
  });

  it('starts keyboard focus on the primary button, not the language list', async () => {
    const { default: GettingStartedModal } = await import('../components/modals/GettingStartedModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage('en');

    render(<GettingStartedModal onClose={() => undefined} />);
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });

    expect(screen.getByRole('button', { name: 'Close' })).toHaveFocus();
  });

  it('renders getting-started resource links from the active locale', async () => {
    const { default: GettingStartedModal } = await import('../components/modals/GettingStartedModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <GettingStartedModal
        onClose={() => undefined}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Recursos' }));

    expect(screen.getByText('Wiki y documentación')).toBeInTheDocument();
    expect(screen.getByText('Aprende a crear flujos de trabajo y usar nodos')).toBeInTheDocument();
    expect(screen.queryByText('Aprende a crear workflows y usar nodos')).not.toBeInTheDocument();
    expect(screen.getByText('Repositorio de GitHub')).toBeInTheDocument();
    expect(screen.getByText('Código fuente, releases e incidencias')).toBeInTheDocument();
    expect(screen.getByText('Reportar una incidencia')).toBeInTheDocument();
    expect(screen.getByText('Reportes de bugs y solicitudes de funciones')).toBeInTheDocument();
    expect(screen.getByText('Guía de inicio')).toBeInTheDocument();
    expect(screen.getByText('La documentación se abre en tu navegador')).toBeInTheDocument();
    expect(screen.queryByText('Ayuda en la app')).not.toBeInTheDocument();
  });

  it('renders getting-started quick-start guidance from the active locale', async () => {
    const { default: GettingStartedModal } = await import('../components/modals/GettingStartedModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');
    // The Run key is read from the binding table, so it is the one in effect.
    const commands = installTestCommands();
    onTestFinished(() => commands.dispose());

    render(
      <GettingStartedModal
        onClose={() => undefined}
      />,
    );

    const expectFullText = (text: string) => {
      expect(screen.getByText((_, node) => node?.textContent === text)).toBeInTheDocument();
    };

    expect(screen.getByText('Inicio rápido')).toBeInTheDocument();
    expectFullText('Abre el panel Plantillas (Ctrl+3) para cargar un pipeline integrado.');
    expect(screen.getByText('Haz clic en un campo de un nodo para editarlo. Haz clic derecho en un nodo para ver más opciones.')).toBeInTheDocument();
    expectFullText('Presiona Ctrl+Enter para validar y ejecutar tu flujo de trabajo.');
    expectFullText('Sigue el progreso en los nodos. Abre la Consola desde la barra lateral para ver los registros.');
    expect(screen.queryByText(/doble clic/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Ctrl\+`/)).not.toBeInTheDocument();
    expectFullText('Consejo: usa el Asistente de IA (Ctrl+Shift+A) para generar flujos de trabajo desde descripciones en lenguaje natural.');
    expect(screen.queryByText((_, node) => node?.textContent === 'Presiona Ctrl+R para validar y ejecutar tu workflow.')).not.toBeInTheDocument();
    expect(screen.queryByText((_, node) => node?.textContent === 'Consejo: usa el Asistente de IA (Ctrl+Shift+A) para generar workflows desde descripciones en lenguaje natural.')).not.toBeInTheDocument();
  });

  it('renders getting-started recents and news status from the active locale', async () => {
    const { default: GettingStartedModal } = await import('../components/modals/GettingStartedModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');
    const olderOpenedAt = new Date('2026-05-03T09:30:00.000Z').getTime();
    localStorage.setItem('bionodulo.recentWorkflows', JSON.stringify([
      {
        id: 'recent-1',
        name: 'RNA QC',
        source: 'template',
        openedAt: Date.now() - 2 * 60 * 1000,
        nodeCount: 3,
        tags: ['rna'],
      },
      {
        id: 'recent-2',
        name: 'Older workflow',
        source: 'manual',
        openedAt: olderOpenedAt,
        nodeCount: 1,
        tags: [],
      },
    ]));
    localStorage.setItem('bionodulo.releases.cache', JSON.stringify({
      fetchedAt: Date.now(),
      releases: [{
        version: 'BioNodulo 3.0',
        date: '2026-01-01',
        url: 'https://example.com/release',
        items: ['Cached release item'],
      }],
    }));

    render(
      <GettingStartedModal
        onClose={() => undefined}
        onOpenRecent={() => undefined}
      />,
    );

    expect(screen.getByText('Flujos de trabajo recientes')).toBeInTheDocument();
    expect(screen.queryByText('Workflows recientes')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Todo' })).toBeInTheDocument();
    expect(screen.getByTitle('Abrir RNA QC')).toBeInTheDocument();
    expect(screen.getByText((_, node) => node?.textContent === 'Plantilla - 3 nodos - hace 2 min')).toBeInTheDocument();
    expect(screen.getByTitle('Abrir Older workflow')).toBeInTheDocument();
    expect(screen.getByText((_, node) => node?.textContent === `Manual - 1 nodo - ${new Date(olderOpenedAt).toLocaleDateString('es')}`)).toBeInTheDocument();
    expect(screen.queryByText((_, node) => node?.textContent === `Manual - 1 nodo - ${new Date(olderOpenedAt).toLocaleDateString()}`)).not.toBeInTheDocument();
    expect(screen.getAllByTitle('Editar etiquetas')).toHaveLength(2);
    expect(screen.getAllByTitle('Olvidar esta entrada')).toHaveLength(2);

    fireEvent.click(screen.getAllByTitle('Editar etiquetas')[0]);

    expect(screen.getByLabelText('Editar etiquetas (separadas por comas)')).toBeInTheDocument();
    expect(screen.getByPlaceholderText('etiqueta1, etiqueta2')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Novedades' }));

    expect(screen.getByText('Desde releases de GitHub - 1 entrada')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Actualizar' })).toHaveAttribute('title', 'Volver a cargar notas de versión');
    expect(screen.getByRole('link', { name: 'Ver en GitHub' })).toHaveAttribute('href', 'https://example.com/release');
    expect(screen.getByText('Cached release item')).toBeInTheDocument();
    expect(screen.queryByTitle('Volver a cargar release notes')).not.toBeInTheDocument();
  });

  it('renders bundled release notes from the active locale when live releases fail', async () => {
    const { default: GettingStartedModal } = await import('../components/modals/GettingStartedModal');
    const { default: i18n, setLanguage } = await import('../i18n');

    await setLanguage('es');
    const releaseError = new TypeError('offline');
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(releaseError));

    render(
      <GettingStartedModal
        onClose={() => undefined}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Novedades' }));

    expect(await screen.findByText('Modo sin conexión - mostrando changelog incluido')).toBeInTheDocument();
    expect(loggingMock.logError).toHaveBeenCalledWith('gettingStarted.releases.fetch', releaseError);
    expect(i18n.t('gettingStarted.changelog.v2.items.commandPalette')).toBe('Paleta de comandos, atajos, notificaciones, diálogos y flujo de paneles de BioNodulo');
    expect(i18n.t('gettingStarted.changelog.v2.items.templates')).toBe('Rediseño de galería de plantillas con previsualizaciones, ranking de búsqueda, etiquetas y resúmenes de pasos del flujo de trabajo');
    expect(i18n.t('gettingStarted.changelog.alpha15.items.isolatedEnvironments')).toBe('Entornos aislados por flujo de trabajo con entornos direccionados por contenido');
    expect(i18n.t('gettingStarted.changelog.alpha11.items.workflowExport')).toBe('Exportación de flujos de trabajo a Snakemake, Nextflow, CWL y Galaxy');
    expect(i18n.t('gettingStarted.changelog.alpha10.items.workflowCanvas')).toBe('Lienzo de flujos de trabajo con nodos bioinformáticos personalizados');
    expect(screen.getByText('Paleta de comandos, atajos, notificaciones, diálogos y flujo de paneles de BioNodulo')).toBeInTheDocument();
    expect(screen.getByText('Rediseño de galería de plantillas con previsualizaciones, ranking de búsqueda, etiquetas y resúmenes de pasos del flujo de trabajo')).toBeInTheDocument();
    expect(screen.getByText('Rediseño completo del panel de entornos con migración a pixi')).toBeInTheDocument();
    expect(screen.getByText('Entornos aislados por flujo de trabajo con entornos direccionados por contenido')).toBeInTheDocument();
    expect(screen.getByText('Asistente de IA con llamadas a herramientas para construir flujos de trabajo')).toBeInTheDocument();
    expect(screen.getByText('Exportación de flujos de trabajo a Snakemake, Nextflow, CWL y Galaxy')).toBeInTheDocument();
    expect(screen.queryByText('Asistente de IA con llamadas a herramientas para construir workflows')).not.toBeInTheDocument();
    expect(screen.getByText('Panel superpuesto de monitor de hardware')).toBeInTheDocument();
    expect(screen.getByText('Versión inicial de BioNodulo v2')).toBeInTheDocument();
    expect(screen.getByText('Lienzo de flujos de trabajo con nodos bioinformáticos personalizados')).toBeInTheDocument();
    expect(screen.queryByText('Rediseño de galería de plantillas con previsualizaciones, ranking de búsqueda, etiquetas y resúmenes de pasos del workflow')).not.toBeInTheDocument();
    expect(screen.queryByText('Entornos aislados por workflow con entornos direccionados por contenido')).not.toBeInTheDocument();
    expect(screen.queryByText('Exportación de workflows a Snakemake, Nextflow, CWL y Galaxy')).not.toBeInTheDocument();
    expect(screen.queryByText('Lienzo de workflows con nodos bioinformáticos personalizados')).not.toBeInTheDocument();
    expect(screen.queryByText('BioNodulo command palette, keybindings, toasts, dialogs, and panel workflow')).not.toBeInTheDocument();
    expect(screen.queryByText(/toasts/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Rework/)).not.toBeInTheDocument();
    expect(screen.queryByText(/backend/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Overlay/)).not.toBeInTheDocument();
  });

  it('renders missing GitHub release names from the active locale', async () => {
    const { default: GettingStartedModal } = await import('../components/modals/GettingStartedModal');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      json: () => Promise.resolve([{
        published_at: '2026-02-01T00:00:00Z',
        body: '- Release body item',
      }]),
    }));

    render(
      <GettingStartedModal
        onClose={() => undefined}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Novedades' }));

    expect(await screen.findByText('Sin release')).toBeInTheDocument();
    expect(screen.queryByText('unreleased')).not.toBeInTheDocument();
  });
});
