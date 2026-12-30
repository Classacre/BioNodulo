import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const loggingMock = vi.hoisted(() => ({
  logError: vi.fn(),
}));

vi.mock('../state/logging', () => loggingMock);

describe('SettingsPanel shell i18n', () => {
  let fetchSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    loggingMock.logError.mockReset();
    fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({}), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    }));
  });

  afterEach(async () => {
    const { collabSessionAtom, IDLE_COLLAB_SESSION } = await import('../state/collabSession');
    (await import('jotai')).getDefaultStore().set(collabSessionAtom, IDLE_COLLAB_SESSION);
    const { setLanguage } = await import('../i18n');
    const { dismissAllNotifications } = await import('../state/notifications');
    await setLanguage('en');
    dismissAllNotifications();
    fetchSpy.mockRestore();
  });

  it('renders settings shell, search, and section navigation from the active locale', async () => {
    const { default: SettingsPanel } = await import('../components/panels/SettingsPanel');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(<SettingsPanel onClose={() => undefined} />);

    expect(screen.getByRole('dialog', { name: 'Ajustes' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Cerrar' })).toBeInTheDocument();
    expect(screen.getByRole('navigation', { name: 'Secciones de ajustes' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Apariencia' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Lienzo' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Colaboración' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Ejecución' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Archivos' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Asistente de IA' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Telemetría' })).toBeInTheDocument();

    const search = screen.getByRole('searchbox', { name: 'Buscar ajustes' });
    expect(search).toHaveAttribute('placeholder', 'Buscar ajustes... (p. ej. tema, caché)');

    fireEvent.change(search, { target: { value: 'zzzz-no-match' } });

    expect(screen.getByText('Ningún ajuste coincide con "zzzz-no-match"')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Limpiar' })).toBeInTheDocument();
  });

  it('renders Appearance and Canvas setting rows from the active locale', async () => {
    const { default: SettingsPanel } = await import('../components/panels/SettingsPanel');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(<SettingsPanel onClose={() => undefined} />);

    expect(screen.getByText('Tema')).toBeInTheDocument();
    expect(screen.getByText('Ayudas emergentes')).toBeInTheDocument();
    expect(screen.getByText('Mostrar ayudas emergentes al pasar el cursor')).toBeInTheDocument();
    expect(screen.getByText('Tema')).toBeInTheDocument();
    expect(screen.getByText('Cambiar el tema de colores')).toBeInTheDocument();
    expect(screen.getAllByRole('option', { name: 'Claro' }).length).toBeGreaterThan(0);
    expect(screen.getAllByRole('option', { name: 'Oscuro' }).length).toBeGreaterThan(0);
    expect(screen.getByRole('button', { name: 'Restablecer' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Exportar tema' })).toBeInTheDocument();
    expect(screen.getByText('Importar tema')).toBeInTheDocument();
    expect(screen.getByText('Creador de temas')).toBeInTheDocument();
    expect(screen.getByLabelText('Nombre del tema')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Guardar tema' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Lienzo' }));

    expect(screen.getByText('Ajustar a la cuadrícula')).toBeInTheDocument();
    expect(screen.getByText('Alinear nodos a la cuadrícula')).toBeInTheDocument();
    expect(screen.getByText('Bloquear vista')).toBeInTheDocument();
    expect(screen.getByText('Impedir desplazamiento/zoom del lienzo')).toBeInTheDocument();
    // Workflows are always kept; there is no setting that claims to turn that on.
    expect(screen.queryByText('Guardado automático')).not.toBeInTheDocument();
    expect(screen.getByText('Sombra del nodo')).toBeInTheDocument();
  });

  it('renders Collaboration, Cache, Execution, and Files rows from the active locale', async () => {
    const { default: SettingsPanel } = await import('../components/panels/SettingsPanel');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');
    // A session is on.
    const { collabSessionAtom, IDLE_COLLAB_SESSION } = await import('../state/collabSession');
    const { getDefaultStore } = await import('jotai');
    getDefaultStore().set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' });

    render(<SettingsPanel workflowId="demo" onClose={() => undefined} />);

    fireEvent.click(screen.getByRole('button', { name: 'Colaboración' }));

    expect(screen.getByText('Modo')).toBeInTheDocument();
    expect(screen.getByText('BioNodulo inicia sin conexión. Crea o únete a una sala temporal cuando quieras edición compartida.')).toBeInTheDocument();
    expect(screen.getByText('Activado')).toBeInTheDocument();
    expect(screen.getByText('Crear enlace')).toBeInTheDocument();
    expect(screen.getByText('Iniciar una sala temporal y copiar un enlace para otros usuarios.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Crear' })).toBeInTheDocument();
    expect(screen.getByText('Unirse con enlace')).toBeInTheDocument();
    expect(screen.getByText('Pega un enlace de colaboración de BioNodulo o ID de sala.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Unirse' })).toBeInTheDocument();
    expect(screen.getByText('Enlace actual')).toBeInTheDocument();
    expect(screen.getByText('Enlace temporal para este servidor BioNodulo en ejecución.')).toBeInTheDocument();
    expect(screen.getByText('Detener colaboración')).toBeInTheDocument();
    expect(screen.getByText('Devolver este navegador al modo sin conexión.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Detener' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Caché' }));

    expect(screen.getByText('Activar caché')).toBeInTheDocument();
    expect(screen.getByText('Guardar resultados de nodos de flujo de trabajo entre ejecuciones')).toBeInTheDocument();
    expect(screen.getByText('Limpiar caché')).toBeInTheDocument();
    expect(screen.getByText('Elimina todos los resultados guardados. La próxima ejecución hace todo de nuevo y vuelve a descargar los archivos de direcciones web, también los grandes.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Limpiar' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Ejecución' }));

    expect(screen.getByText('Tamaño de historial de cola')).toBeInTheDocument();
    expect(screen.getByText('Entradas máximas del historial')).toBeInTheDocument();
    expect(screen.getByText('Nodos en paralelo')).toBeInTheDocument();
    expect(screen.getByText('Huella de caché')).toBeInTheDocument();
    expect(screen.getByText('Aislamiento de entorno')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Archivos' }));

    expect(screen.getByText('Mostrar archivos ocultos')).toBeInTheDocument();
    expect(screen.getByText('Mostrar dotfiles')).toBeInTheDocument();
  });

  it('renders AI and Telemetry rows from the active locale', async () => {
    const { default: SettingsPanel } = await import('../components/panels/SettingsPanel');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(<SettingsPanel onClose={() => undefined} />);

    fireEvent.click(screen.getByRole('button', { name: 'Asistente de IA' }));

    expect(screen.getByText('Proveedor')).toBeInTheDocument();
    expect(screen.getByText('Proveedor de API LLM')).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'Proxy LiteLLM' })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'Personalizado compatible con OpenAI' })).toBeInTheDocument();
    expect(screen.getByText('Modelo')).toBeInTheDocument();
    expect(screen.getByText('Nombre de modelo o cadena de modelo LiteLLM')).toBeInTheDocument();
    expect(screen.getByText('URL base')).toBeInTheDocument();
    expect(screen.getByText('URL base de API para proxy o endpoint personalizado')).toBeInTheDocument();
    expect(screen.getByText('Clave API')).toBeInTheDocument();
    expect(screen.getByText('Tu clave API')).toBeInTheDocument();
    expect(screen.getByText('Temperatura')).toBeInTheDocument();
    expect(screen.getByText('Temperatura de muestreo')).toBeInTheDocument();
    expect(screen.getByText('Tokens máximos')).toBeInTheDocument();
    expect(screen.getByText('Tokens máximos de respuesta')).toBeInTheDocument();
    expect(screen.getByPlaceholderText('http://localhost:4000/v1')).toBeInTheDocument();
    expect(screen.getByPlaceholderText('sk-...')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Telemetría' }));

    expect(screen.getByText('Registrar eventos de diagnóstico')).toBeInTheDocument();
    expect(screen.getByText('Captura un registro circular local de eventos de interfaz para depuración. Nunca sale de tu máquina.')).toBeInTheDocument();
    expect(screen.getByText('Registro')).toBeInTheDocument();
    expect(screen.getByText('0 eventos almacenados (límite 200)')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Exportar' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Limpiar' })).toBeInTheDocument();
  });

  it('shows palette toasts from the active locale', async () => {
    const { default: SettingsPanel } = await import('../components/panels/SettingsPanel');
    const { setLanguage } = await import('../i18n');
    const { getNotificationsSnapshot } = await import('../state/notifications');

    await setLanguage('es');

    const createObjectURL = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:palette');
    const revokeObjectURL = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
    const linkClick = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);

    try {
      render(<SettingsPanel onClose={() => undefined} />);

      fireEvent.click(screen.getByRole('button', { name: 'Exportar tema' }));

      expect(getNotificationsSnapshot().at(0)?.title).toBe('Tema exportado');

      const fileInput = document.querySelector<HTMLInputElement>('input[type="file"]');
      expect(fileInput).not.toBeNull();
      const invalidPalette = new File(['{}'], 'invalid.palette.json', { type: 'application/json' });
      fireEvent.change(fileInput!, { target: { files: [invalidPalette] } });

      await waitFor(() => expect(getNotificationsSnapshot().at(0)?.title).toBe('No se pudo importar el tema'));
      expect(loggingMock.logError).toHaveBeenCalledWith('settings.palette.import', expect.any(Error));
    } finally {
      createObjectURL.mockRestore();
      revokeObjectURL.mockRestore();
      linkClick.mockRestore();
    }
  });

  it('imports an exported theme as a copy that keeps the rules of its original', async () => {
    const { default: SettingsPanel } = await import('../components/panels/SettingsPanel');
    const { applyPalette, getActivePaletteId, listPalettes, removeCustomPalette, setActivePaletteId } = await import('../state/palettes');
    const files: Blob[] = [];
    const createObjectURL = vi.spyOn(URL, 'createObjectURL').mockImplementation(file => { files.push(file as Blob); return 'blob:palette'; });
    const revokeObjectURL = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
    const linkClick = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
    const importText = (text: string) => fireEvent.change(document.querySelector('input[type="file"]')!, {
      target: { files: [new File([text], 'theme.palette.json', { type: 'application/json' })] },
    });

    try {
      setActivePaletteId('fluorescence');
      render(<SettingsPanel onClose={() => undefined} />);
      fireEvent.click(screen.getByRole('button', { name: 'Export theme' }));
      const text = await files[0].text();

      // As it was exported: a theme of its own beside the built-in one, not a second one with its id.
      importText(text);
      await waitFor(() => expect(getActivePaletteId()).toBe('fluorescence-copy'));
      expect(listPalettes().filter(palette => palette.id === 'fluorescence')).toHaveLength(1);
      expect(document.documentElement.dataset.palette).toBe('fluorescence');

      // Under an id a person gave it.
      importText(JSON.stringify({ ...JSON.parse(text), id: 'evening', name: 'Evening' }));
      await waitFor(() => expect(getActivePaletteId()).toBe('evening'));
      expect(document.documentElement.dataset.palette).toBe('fluorescence');
    } finally {
      act(() => {
        removeCustomPalette('fluorescence-copy');
        removeCustomPalette('evening');
        setActivePaletteId('light');
        applyPalette('light');
      });
      createObjectURL.mockRestore();
      revokeObjectURL.mockRestore();
      linkClick.mockRestore();
    }
  });

  it('gives a theme file without preview colours the theme\'s own, and refuses one whose colours are none', async () => {
    const { default: SettingsPanel } = await import('../components/panels/SettingsPanel');
    const { applyPalette, getActivePaletteId, listPalettes, removeCustomPalette, setActivePaletteId } = await import('../state/palettes');
    const { getNotificationsSnapshot } = await import('../state/notifications');
    const theme = { id: 'by-hand', name: 'By hand', mode: 'dark', light: {}, dark: { accent: '#ff8800', canvas: '#101010', surface: '#202020' } };
    const importTheme = (file: unknown) => fireEvent.change(document.querySelector('input[type="file"]')!, {
      target: { files: [new File([JSON.stringify(file)], 'theme.palette.json', { type: 'application/json' })] },
    });

    try {
      render(<SettingsPanel onClose={() => undefined} />);
      importTheme(theme);
      await waitFor(() => expect(getActivePaletteId()).toBe('by-hand'));
      expect(listPalettes().find(palette => palette.id === 'by-hand')?.preview).toEqual(['#ff8800', '#101010', '#202020']);
      expect(screen.getByRole('button', { name: 'By hand' }).querySelectorAll('.palette-swatches i')).toHaveLength(3);

      for (const broken of [null, { ...theme, id: 'broken', dark: { accent: 5 } }, { ...theme, id: 'broken', name: { en: 'x' } }, { ...theme, id: 'broken', light: 'white' }]) {
        loggingMock.logError.mockClear();
        importTheme(broken);
        await waitFor(() => expect(loggingMock.logError).toHaveBeenCalledWith('settings.palette.import', expect.any(Error)));
        expect(getNotificationsSnapshot().at(0)?.message).toBe('Invalid theme file');
      }
      expect(listPalettes().some(palette => palette.id === 'broken')).toBe(false);
      expect(getActivePaletteId()).toBe('by-hand');
    } finally {
      act(() => {
        removeCustomPalette('by-hand');
        setActivePaletteId('light');
        applyPalette('light');
      });
    }
  });

  it.each([
    ['none', undefined], ['an empty list', []], ['a text', '#ff8800'], ['no colours', [{}, 1]],
  ])('lists a theme that was saved with %s as its preview', async (_name, preview) => {
    const { default: SettingsPanel } = await import('../components/panels/SettingsPanel');
    const { addCustomPalette, removeCustomPalette } = await import('../state/palettes');
    addCustomPalette({ id: 'saved-before', name: 'Saved before', light: { accent: '#ff8800' }, dark: {}, preview } as never);
    try {
      render(<SettingsPanel onClose={() => undefined} />);
      const swatches = screen.getByRole('button', { name: 'Saved before' }).querySelectorAll<HTMLElement>('.palette-swatches i');
      expect(swatches).toHaveLength(3);
      expect(swatches[0]).toHaveStyle({ background: '#ff8800' });
    } finally {
      act(() => removeCustomPalette('saved-before'));
    }
  });

  it('logs cache clear failures while preserving the error toast', async () => {
    const { default: SettingsPanel } = await import('../components/panels/SettingsPanel');
    const { getNotificationsSnapshot } = await import('../state/notifications');
    const clearError = new Error('cache endpoint unavailable');
    fetchSpy.mockRejectedValueOnce(clearError);

    render(<SettingsPanel onClose={() => undefined} />);

    fireEvent.click(screen.getByRole('button', { name: 'Cache' }));
    fireEvent.click(screen.getByRole('button', { name: 'Clear' }));

    await waitFor(() => expect(getNotificationsSnapshot().at(0)?.title).toBe('Failed to clear cache'));
    expect(getNotificationsSnapshot().at(0)?.message).toBe('Server unreachable');
    expect(loggingMock.logError).toHaveBeenCalledWith('settings.cache.clear', clearError);
  });

  it('uses the active locale for built-in palette preview names and descriptions', async () => {
    const { default: SettingsPanel } = await import('../components/panels/SettingsPanel');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(<SettingsPanel onClose={() => undefined} />);

    expect(screen.getByRole('button', { name: 'Estación de campo' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Field Station' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Alto contraste' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'High Contrast' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Clínica' })).toHaveAttribute(
      'title',
      'Tema clínico de alto contraste para estación de trabajo.',
    );
    expect(screen.getByRole('button', { name: 'Clínica' })).not.toHaveAttribute(
      'title',
      'High-contrast clinical workstation theme.',
    );
  });

  it('offers no Feature flags section and no settings rows that nothing reads', async () => {
    const { default: SettingsPanel } = await import('../components/panels/SettingsPanel');

    render(<SettingsPanel onClose={() => undefined} />);

    expect(screen.queryByRole('button', { name: 'Feature Flags' })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Canvas' }));
    for (const label of [
      'Render Quality', 'Node Shadows', 'Smooth Links', 'Inline node previews',
      'Auto-arrange around previews', 'Color by Status', 'Link Color',
    ]) {
      expect(screen.queryByText(label)).not.toBeInTheDocument();
    }
    expect(screen.getByText('Node shadow')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Collaboration' }));
    expect(screen.queryByText('Presence Cursors')).not.toBeInTheDocument();
  });
});

describe('SettingsPanel generated rows', () => {
  let fetchSpy: ReturnType<typeof vi.spyOn>;

  const settingsPosts = () => fetchSpy.mock.calls
    .filter(([url, init]) => String(url).endsWith('/api/settings') && (init as RequestInit | undefined)?.method === 'POST')
    .map(([, init]) => JSON.parse(String((init as RequestInit).body)).settings as Record<string, unknown>);

  beforeEach(() => {
    fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response('{}', {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    }));
  });

  afterEach(async () => {
    const { DEFAULT_SETTINGS } = await import('../settings/schema');
    const { setSettings, setSettingsEditorMode } = await import('../settings/store');
    setSettingsEditorMode(false);
    setSettings(DEFAULT_SETTINGS);
    // Send the reset now, while fetch is still stubbed.
    window.dispatchEvent(new Event('pagehide'));
    fetchSpy.mockRestore();
  });

  it('renders every toggle as a switch that the keyboard can flip', async () => {
    const { default: userEvent } = await import('@testing-library/user-event');
    const { default: SettingsPanel } = await import('../components/panels/SettingsPanel');
    const { getSetting } = await import('../settings/store');
    const user = userEvent.setup();

    render(<SettingsPanel onClose={() => undefined} />);
    fireEvent.click(screen.getByRole('button', { name: 'Canvas' }));

    expect(document.querySelectorAll('div.toggle')).toHaveLength(0);
    expect(screen.getAllByRole('switch').length).toBeGreaterThanOrEqual(12);
    const snap = screen.getByRole('switch', { name: 'Snap to grid' });
    expect(snap).toHaveAttribute('aria-checked', 'false');

    snap.focus();
    await user.keyboard(' ');
    expect(snap).toHaveAttribute('aria-checked', 'true');
    expect(getSetting('bionodulo.snapToGrid')).toBe(true);

    await user.keyboard('{Enter}');
    expect(snap).toHaveAttribute('aria-checked', 'false');
    expect(getSetting('bionodulo.snapToGrid')).toBe(false);
  });

  it('applies a text setting on blur, not per keystroke', async () => {
    const { default: SettingsPanel } = await import('../components/panels/SettingsPanel');
    const { getSetting } = await import('../settings/store');

    render(<SettingsPanel onClose={() => undefined} />);
    fireEvent.click(screen.getByRole('button', { name: 'AI Assistant' }));
    const model = screen.getByRole('textbox', { name: 'Model' });

    fireEvent.change(model, { target: { value: 'g' } });
    fireEvent.change(model, { target: { value: 'gpt-5' } });
    expect(getSetting('bionodulo.llm.model')).toBe('gpt-4.1-mini');

    fireEvent.blur(model);
    expect(getSetting('bionodulo.llm.model')).toBe('gpt-5');
    await waitFor(() => expect(settingsPosts()).toEqual([{ 'bionodulo.llm.model': 'gpt-5' }]));
  });

  it('drops a field draft on Escape and keeps the dialog open until the next Escape', async () => {
    const { default: SettingsPanel } = await import('../components/panels/SettingsPanel');
    const { getSetting, REMOTE_WRITE_DELAY_MS } = await import('../settings/store');
    const onClose = vi.fn();

    render(<SettingsPanel onClose={onClose} />);
    fireEvent.click(screen.getByRole('button', { name: 'AI Assistant' }));
    const model = screen.getByRole('textbox', { name: 'Model' });

    fireEvent.change(model, { target: { value: 'gpt-5' } });
    fireEvent.keyDown(model, { key: 'Escape' });

    expect(onClose).not.toHaveBeenCalled();
    expect(model).toHaveValue('gpt-4.1-mini');
    fireEvent.blur(model);
    expect(getSetting('bionodulo.llm.model')).toBe('gpt-4.1-mini');
    // Past the write batch: nothing was sent.
    await new Promise(resolve => setTimeout(resolve, REMOTE_WRITE_DELAY_MS + 50));
    expect(settingsPosts()).toEqual([]);

    fireEvent.keyDown(model, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('keeps a number when its field is emptied and clamps one out of range', async () => {
    const { default: SettingsPanel } = await import('../components/panels/SettingsPanel');
    const { getSetting } = await import('../settings/store');

    render(<SettingsPanel onClose={() => undefined} />);
    fireEvent.click(screen.getByRole('button', { name: 'Execution' }));
    const workers = screen.getByRole('spinbutton', { name: 'Parallel nodes' });

    fireEvent.change(workers, { target: { value: '' } });
    fireEvent.blur(workers);
    expect(workers).toHaveValue(4);
    expect(getSetting('bionodulo.execution.maxWorkers')).toBe(4);

    fireEvent.change(workers, { target: { value: '200' } });
    fireEvent.keyDown(workers, { key: 'Enter' });
    expect(getSetting('bionodulo.execution.maxWorkers')).toBe(64);
    expect(workers).toHaveValue(64);
  });

  it('shows whether an API key is saved and never shows or stores the key', async () => {
    const { default: SettingsPanel } = await import('../components/panels/SettingsPanel');

    render(<SettingsPanel onClose={() => undefined} />);
    fireEvent.click(screen.getByRole('button', { name: 'AI Assistant' }));
    expect(screen.getByText('Not set')).toBeInTheDocument();
    const field = screen.getByLabelText('API key');
    expect(field).toHaveAttribute('type', 'password');

    fireEvent.change(field, { target: { value: 'sk-test-only' } });
    expect(settingsPosts()).toEqual([]);
    fireEvent.keyDown(field, { key: 'Enter' });

    expect(screen.getByText('Saved')).toBeInTheDocument();
    expect(field).toHaveValue('');
    expect(localStorage.getItem('bionodulo.settings') ?? '').not.toContain('sk-test-only');
    await waitFor(() => expect(settingsPosts()).toEqual([{ 'bionodulo.llm.apiKey': 'sk-test-only' }]));

    fireEvent.click(screen.getByRole('button', { name: 'Clear' }));
    expect(screen.getByText('Not set')).toBeInTheDocument();
    await waitFor(() => expect(settingsPosts()).toEqual([
      { 'bionodulo.llm.apiKey': 'sk-test-only' },
      { 'bionodulo.llm.apiKey': '' },
    ]));
  });

  it('counts matches from the rows and shows no heading without rows', async () => {
    const { default: SettingsPanel } = await import('../components/panels/SettingsPanel');

    render(<SettingsPanel onClose={() => undefined} />);
    const search = screen.getByRole('searchbox', { name: 'Search settings' });
    fireEvent.change(search, { target: { value: 'ollama' } });

    expect(screen.getByText('1 match')).toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: 'Model' })).toBeInTheDocument();
    expect(document.querySelectorAll('.setting-row')).toHaveLength(1);
    expect([...document.querySelectorAll('.settings-group-title')].map(node => node.textContent)).toEqual(['AI Assistant']);

    // "Canvas" is a section title; only rows whose own text says it are shown, under their own heading.
    fireEvent.change(search, { target: { value: 'canvas' } });
    const groups = [...document.querySelectorAll('.settings-group')];
    expect(groups.length).toBeGreaterThan(0);
    for (const group of groups) expect(group.querySelectorAll('.setting-row').length).toBeGreaterThan(0);
  });

  it('hides the local-host settings in the cloud editor', async () => {
    const { default: SettingsPanel } = await import('../components/panels/SettingsPanel');
    const { setSettingsEditorMode } = await import('../settings/store');
    setSettingsEditorMode(true);

    render(<SettingsPanel onClose={() => undefined} />);

    expect(screen.queryByRole('button', { name: 'AI Assistant' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Cache' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Execution' }));
    expect(screen.getByRole('switch', { name: 'Open the History panel when a run starts' })).toBeInTheDocument();
    // The cloud runner installs what a cloud run needs: nothing to install here.
    expect(screen.queryByRole('switch', { name: 'Install missing tools when you press Run' })).not.toBeInTheDocument();
    expect(screen.queryByText('Parallel nodes')).not.toBeInTheDocument();
    expect(screen.queryByText('Queue history size')).not.toBeInTheDocument();
  });
});
