// Parts of the editor that are fetched on their first use, not with the
// editor: the workspace file picker, a node's log window and the templates
// bundled with the editor. Every case starts with fresh modules, so nothing
// has been fetched; `code` counts the fetches of the part and refuses them
// while `refused` is set. Vitest hands the import its own error for a refused
// module, so the dialog is the general one of a surface that failed.
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { measureCanvasInTests } from './helpers/canvasHarness';

vi.mock('../api/client', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/client')>()),
  apiGet: vi.fn(async (path: string) => {
    if (!path.startsWith('/workspace/files')) throw new Error('offline');
    return { path: '.', entries: [{ name: 'notes.txt', path: 'notes.txt', type: 'file' }] };
  }),
  apiGetText: vi.fn(async () => { throw new Error('offline'); }),
  apiPost: vi.fn(async () => { throw new Error('offline'); }),
}));
const notifyCodeLoadFailure = vi.hoisted(() => vi.fn(() => true));
vi.mock('../utils/codeLoadNotice', () => ({ notifyCodeLoadFailure }));

const code = { fetches: 0, refused: false };
function fetched(importOriginal: () => Promise<unknown>) {
  code.fetches += 1;
  if (code.refused) throw new TypeError('Failed to fetch dynamically imported module: /assets/part.js');
  return importOriginal();
}

measureCanvasInTests();

let consoleErrors: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  vi.resetModules();
  notifyCodeLoadFailure.mockClear();
  code.fetches = 0;
  code.refused = false;
  consoleErrors = vi.spyOn(console, 'error').mockImplementation(() => undefined);
  vi.doMock('../components/canvas/WorkspaceFilePicker', fetched);
  vi.doMock('../components/canvas/NodeLogsPopover', fetched);
  vi.doMock('../bundledTemplates', fetched);
});
afterEach(() => {
  cleanup();
  consoleErrors.mockRestore();
  vi.doUnmock('../components/canvas/WorkspaceFilePicker');
  vi.doUnmock('../components/canvas/NodeLogsPopover');
  vi.doUnmock('../bundledTemplates');
});

// The first load of a real part is slow in a test: its modules are transformed then.
const SLOW = { timeout: 15000 };

describe('the workspace file picker', () => {
  async function fileField(language: 'en' | 'es' = 'en') {
    const { setLanguage } = await import('../i18n');
    await setLanguage(language);
    const { default: ParamControl } = await import('../components/canvas/ParamControl');
    const onCommit = vi.fn();
    render(<ParamControl variant="node" pKey="file" spec={{ type: 'FILE' }} value="" optional={false} onCommit={onCommit} />);
    return { onCommit, browse: screen.getByRole('button', { name: /File/ }) };
  }

  it.each([
    ['en', 'Choose a file', 'Filter'],
    ['es', 'Elige un archivo', 'Filtrar'],
  ] as const)('is fetched once, by the first Browse, and shows its strings (%s)', async (language, title, filter) => {
    const { browse, onCommit } = await fileField(language);
    expect(code.fetches).toBe(0);

    fireEvent.click(browse);
    fireEvent.click(browse);
    const picker = await screen.findByRole('dialog', { name: title }, SLOW);
    expect(within(picker).getByRole('searchbox', { name: filter })).toBeInTheDocument();
    const file = await within(picker).findByRole('button', { name: 'notes.txt' });
    expect(picker).not.toHaveTextContent('canvas.file');
    expect(code.fetches).toBe(1);

    fireEvent.click(file);
    expect(onCommit).toHaveBeenCalledExactlyOnceWith('notes.txt');
    fireEvent.click(browse);
    const again = await screen.findByRole('dialog', { name: title });
    expect(code.fetches).toBe(1);
    fireEvent.keyDown(within(again).getByRole('searchbox'), { key: 'Escape' });
    expect(screen.queryByRole('dialog')).toBeNull();
  }, 20000);

  it('that could not be fetched says so in a dialog that closes, and the path can still be typed', async () => {
    code.refused = true;
    const { browse, onCommit } = await fileField();
    fireEvent.click(browse);
    const dialog = await screen.findByRole('dialog', undefined, SLOW);
    expect(dialog).toHaveClass('error-boundary-dialog');
    expect(within(dialog).getByRole('button', { name: 'Reload' })).toBeInTheDocument();
    fireEvent.keyDown(within(dialog).getByRole('button', { name: 'Reload' }), { key: 'Escape' });
    expect(screen.queryByRole('dialog')).toBeNull();

    const field = screen.getByLabelText('File');
    fireEvent.change(field, { target: { value: 'reads.fastq' } });
    fireEvent.blur(field);
    expect(onCommit).toHaveBeenCalledWith('reads.fastq');
  }, 20000);
});

describe('the log window of a node', () => {
  async function canvasWithNode(language: 'en' | 'es' = 'en') {
    const { setLanguage } = await import('../i18n');
    await setLanguage(language);
    const { CanvasHarness, trimNode } = await import('./helpers/canvasHarness');
    const { nodeLogsTargetAtom } = await import('../features/runFeedback/runResults');
    const view = render(<CanvasHarness nodes={[trimNode('n0', 0, 0)]} />);
    await waitFor(() => expect(view.container.querySelector('.react-flow__node')).not.toBeNull(), SLOW);
    const store = getDefaultStore();
    return {
      view,
      openLogs: () => act(() => store.set(nodeLogsTargetAtom, 'n0')),
      target: () => store.get(nodeLogsTargetAtom),
    };
  }

  it.each([
    ['en', 'Node logs', 'No logs for this node yet. Run the workflow to produce output.', '0 lines'],
    ['es', 'Registros del nodo', /\w/, /^0 /],
  ] as const)('is fetched once, by the first look at a log, and shows its strings (%s)', async (language, name, empty, count) => {
    const { openLogs } = await canvasWithNode(language);
    expect(code.fetches).toBe(0);
    openLogs();
    const popover = await screen.findByRole('dialog', { name }, SLOW);
    expect(popover.querySelector('.node-logs-popover-empty')).toHaveTextContent(empty);
    expect(popover.querySelector('.node-logs-popover-count')).toHaveTextContent(count);
    expect(popover).not.toHaveTextContent('canvas.nodeLogs');
    expect(code.fetches).toBe(1);
  }, 20000);

  it('that could not be fetched says so in a dialog that closes, and the canvas stays', async () => {
    code.refused = true;
    const { view, openLogs, target } = await canvasWithNode();
    openLogs();
    const dialog = await screen.findByRole('dialog', undefined, SLOW);
    expect(dialog).toHaveClass('error-boundary-dialog');
    expect(within(dialog).getByRole('button', { name: 'Reload' })).toBeInTheDocument();
    fireEvent.click(within(dialog).getByText('Close'));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(target()).toBeNull();
    expect(view.container.querySelector('.react-flow__node')).not.toBeNull();
  }, 20000);
});

describe('the templates bundled with the editor', () => {
  it('are fetched only when the host cannot list its own', async () => {
    const { apiGet } = await import('../api/client');
    const { fetchTemplateList } = await import('../features/templates/templateList');
    vi.mocked(apiGet).mockResolvedValueOnce({ templates: [{ id: 'one', name: 'One', filename: 'one.json' }] });
    expect((await fetchTemplateList()).templates.map(template => template.id)).toEqual(['one']);
    expect(code.fetches).toBe(0);

    const bundled = await fetchTemplateList();
    expect(bundled.failed).toBe(false);
    expect(bundled.templates.length).toBeGreaterThan(1);
    expect(code.fetches).toBe(1);
  }, 20000);

  it('that could not be fetched are told, and the caller learns of it', async () => {
    code.refused = true;
    const { getLocalTemplateWorkflow, listLocalTemplates } = await import('../localTemplates');
    const { fetchTemplateList } = await import('../features/templates/templateList');
    await expect(listLocalTemplates()).rejects.toThrow();
    expect(notifyCodeLoadFailure).toHaveBeenCalledTimes(1);
    await expect(getLocalTemplateWorkflow('fastq_qc_pipeline.json')).rejects.toThrow();
    await expect(fetchTemplateList()).resolves.toEqual({ templates: [], failed: true });
  });
});

describe('Help > Welcome', () => {
  it('marks the Run key inside the Spanish sentence', async () => {
    const { setLanguage } = await import('../i18n');
    await setLanguage('es');
    const { installTestCommands } = await import('./helpers/commands');
    const commands = installTestCommands();
    const { default: GettingStartedModal } = await import('../components/modals/GettingStartedModal');
    render(<GettingStartedModal onClose={() => undefined} />);
    const step = within(screen.getByRole('dialog')).getAllByRole('listitem')[3];
    expect(step).toHaveTextContent('Presiona Ctrl+Intro para ejecutar el flujo de trabajo.');
    expect(within(step).getByText('Ctrl+Intro').tagName).toBe('KBD');
    commands.dispose();
  });
});
