// The shell, second pass: an assistant's proposal goes only into the workflow
// it was made for and is one undo step, the right dock gives the focus back to
// where it was opened from, the docks never take the canvas below its
// minimum, the resize handles say and do what is on screen, and the texts
// name the panels by the names they have.
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { getDefaultStore, useAtomValue } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { AIChatStep } from '../api/aiChat';
import type { Workflow, WorkflowNode } from '../types';

// The assistant's answer arrives when the test lets it.
const chat = vi.hoisted(() => ({ steps: [] as unknown[], release: null as null | (() => void) }));
vi.mock('../api/aiChat', () => ({
  streamAIChat: vi.fn(async (_request: unknown, onStep: (step: unknown) => void) => {
    await new Promise<void>(resolve => { chat.release = resolve; });
    for (const step of chat.steps) onStep(step);
  }),
}));
vi.mock('../api/client', () => ({
  ApiError: class ApiError extends Error {},
  apiDelete: vi.fn().mockRejectedValue(new Error('offline')),
  apiGet: vi.fn().mockResolvedValue({}),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));
vi.mock('../mcp/runtime', () => ({ getMcpRuntime: () => undefined }));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));
vi.mock('../components/layout/RunsDrawer', () => ({
  default: () => <aside className="runs-drawer" aria-label="Runs"><input aria-label="Filter runs" /></aside>,
}));
vi.mock('../collab/CommentsPanel', () => ({
  default: () => <div className="comments-drawer" aria-label="Comments"><textarea aria-label="New comment" /></div>,
}));
vi.mock('../components/panels/RuntimeArtifactsPanel', () => ({
  default: () => <div className="rail-panel"><button type="button">Refresh artifacts</button></div>,
}));

import { RightDock, type RightDockProps } from '../components/layout/EditorShell';
import CollabBadge from '../collab/CollabBadge';
import { collabSessionAtom, IDLE_COLLAB_SESSION } from '../state/collabSession';
import { MIN_CANVAS_WIDTH, assistantKeptAtom, rightDockAtom } from '../features/layout/dockLayout';
import { closeRightDock, openPanel, openRightDock } from '../features/layout/layoutActions';
import { RAIL_WIDTH, shellLayoutAtom } from '../features/layout/shellLayout';
import { useShellLayout } from '../features/layout/useShellLayout';
import PanelDock from '../features/panels/PanelDock';
import type { PanelHostContext } from '../features/panels/panelRegistry';
import { WorkflowDocuments, workflowDocuments } from '../features/workflow/documents';
import { LOCAL_WORKFLOWS_KEY } from '../features/workflow/localWorkflowStore';
import { useOwnedWorkflowHistory } from '../hooks/workflow/useOwnedWorkflowHistory';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { setLanguage } from '../i18n';
import en from './englishStrings';
import es from '../i18n/locales/es';
import { cloudConfigAtom, type CloudConfig } from '../state/appAtoms';
import {
  aiDrawerWidthAtom, editorBoundsAtom, floatingPanelsAtom, lastDockSideAtom, openPanelsAtom, panelWidthsAtom, rightDockedPanelsAtom,
} from '../state/layoutAtoms';
import { withWorkflowId } from '../utils/workflowId';

const store = getDefaultStore();

function node(id: string): WorkflowNode {
  return { id, type: 'debug', position: [0, 0], params: {} };
}

function workflow(id: string, name: string, nodeIds: string[]): Workflow {
  return { id, version: '2.0', app: 'bionodulo', name, description: '', nodes: nodeIds.map(node), edges: [], groups: [], outputs: {}, parameters: [] };
}

function resetLayout(windowWidth: number) {
  store.set(openPanelsAtom, []);
  store.set(rightDockAtom, null);
  store.set(assistantKeptAtom, false);
  store.set(lastDockSideAtom, 'left');
  store.set(floatingPanelsAtom, {});
  store.set(rightDockedPanelsAtom, {});
  store.set(panelWidthsAtom, {});
  store.set(aiDrawerWidthAtom, 0);
  store.set(editorBoundsAtom, { windowWidth, width: windowWidth - RAIL_WIDTH, height: 700 });
}

const dockProps = {
  runs: {} as RightDockProps['runs'],
  comments: {} as RightDockProps['comments'],
};

beforeEach(async () => {
  Element.prototype.scrollIntoView = vi.fn();
  store.set(cloudConfigAtom, { editorMode: false, cloudMode: false } as CloudConfig);
  chat.steps = [];
  chat.release = null;
  resetLayout(1440);
  await setLanguage('en');
});

afterEach(() => {
  resetLayout(1440);
  localStorage.clear();
  workflowDocuments.reset();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('a proposal belongs to the workflow it was made for', () => {
  const RNA = workflow('wf-rna', 'RNA-seq QC', ['qc_1']);
  const VARIANTS = workflow('wf-variants', 'Variant calling', ['bwa_1', 'gatk_1', 'vcf_1']);

  // The local editor: its real tabs and undo history, the right dock with the
  // real assistant, and what App does with a proposal the assistant applies.
  function Editor() {
    const tabs = useWorkflow();
    const history = useOwnedWorkflowHistory({
      owner: 'local', documentId: tabs.activeWorkflow.id, workflow: tabs.activeWorkflow, getViewport: () => undefined,
      apply: value => tabs.updateWorkflow(tabs.activeIndex, {
        nodes: value.nodes, edges: value.edges, groups: value.groups, parameters: value.parameters,
      }),
    });
    const applyWorkflow = (wf: Workflow) => {
      workflowDocuments.contentReplaced(tabs.activeWorkflow.id);
      tabs.setWorkflow(tabs.activeIndex, () => withWorkflowId(wf, tabs.activeWorkflow.id));
    };
    const workflowTabs = tabs.workflows.map(wf => ({ id: wf.id, name: wf.name, dirty: false }));
    return (
      <>
        {workflowTabs.map((tab, index) => (
          <span key={tab.id}>
            <button type="button" onClick={() => tabs.setActiveIndex(index)}>{`Tab ${tab.name}`}</button>
            <button type="button" onClick={() => tabs.closeTab(index)}>{`Close ${tab.name}`}</button>
          </span>
        ))}
        <output aria-label="tabs">{tabs.workflows.map(wf => `${wf.name}: ${wf.nodes.map(item => item.id).join(',')}`).join(' | ')}</output>
        <output aria-label="on screen">{tabs.activeWorkflow.name}</output>
        <button type="button" onClick={history.undo}>Undo</button>
        <button type="button" onClick={history.redo}>Redo</button>
        <RightDock
          {...dockProps}
          dock={{ id: 'ai', collapsed: false }}
          workflow={tabs.activeWorkflow}
          applyWorkflow={applyWorkflow}
          tabs={{ tabs: workflowTabs, onChange: tabs.setActiveIndex }}
          aiDrawerRef={() => undefined}
        />
      </>
    );
  }

  const tabsText = () => screen.getByLabelText('tabs').textContent;
  const onScreen = () => screen.getByLabelText('on screen').textContent;

  async function askOnTheOpenTab(question: string) {
    const box = await screen.findByPlaceholderText('Ask about workflows...');
    fireEvent.change(box, { target: { value: question } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => expect(chat.release).not.toBeNull());
  }

  async function answer(steps: AIChatStep[]) {
    chat.steps = steps;
    await act(async () => { chat.release?.(); });
  }

  const trimming: AIChatStep = {
    type: 'propose_changes', content: '', description: 'Adds trimming before QC.',
    workflow: { nodes: [node('qc_1'), node('trim_1')], edges: [] },
  };

  it('is not applied to the tab on screen after a tab switch, offers its own tab, and is applied there as one undo step', async () => {
    localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ version: 1, activeIndex: 0, workflows: [RNA, VARIANTS] }));
    render(<Editor />);
    await askOnTheOpenTab('Add trimming');

    // The person looks at the other workflow while the answer is on its way.
    fireEvent.click(screen.getByRole('button', { name: 'Tab Variant calling' }));
    await answer([trimming]);

    expect(onScreen()).toBe('Variant calling');
    expect(screen.queryByRole('button', { name: 'Apply Changes' })).not.toBeInTheDocument();
    expect(screen.getByRole('note')).toHaveTextContent('Made for "RNA-seq QC". Apply it in that workflow’s tab.');
    expect(tabsText()).toBe('RNA-seq QC: qc_1 | Variant calling: bwa_1,gatk_1,vcf_1');

    fireEvent.click(screen.getByRole('button', { name: 'Go to RNA-seq QC' }));
    expect(onScreen()).toBe('RNA-seq QC');
    expect(screen.queryByRole('note')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Apply Changes' }));
    expect(tabsText()).toBe('RNA-seq QC: qc_1,trim_1 | Variant calling: bwa_1,gatk_1,vcf_1');

    // The tab had no edit before: one undo brings back what it showed, redo the proposal.
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(tabsText()).toBe('RNA-seq QC: qc_1 | Variant calling: bwa_1,gatk_1,vcf_1');
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(tabsText()).toBe('RNA-seq QC: qc_1 | Variant calling: bwa_1,gatk_1,vcf_1');
    fireEvent.click(screen.getByRole('button', { name: 'Redo' }));
    expect(tabsText()).toBe('RNA-seq QC: qc_1,trim_1 | Variant calling: bwa_1,gatk_1,vcf_1');
  });

  it('says so when the workflow it was made for is no longer open, and offers nothing to apply it to', async () => {
    localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ version: 1, activeIndex: 0, workflows: [RNA, VARIANTS] }));
    render(<Editor />);
    await askOnTheOpenTab('Add trimming');
    // Its tab is closed while the answer is on its way.
    fireEvent.click(screen.getByRole('button', { name: 'Close RNA-seq QC' }));
    expect(onScreen()).toBe('Variant calling');
    await answer([trimming]);

    expect(screen.getByRole('note')).toHaveTextContent('Made for "RNA-seq QC", which is not open. Open it to apply this proposal.');
    expect(screen.queryByRole('button', { name: 'Apply Changes' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Go to/ })).not.toBeInTheDocument();
    expect(tabsText()).toBe('Variant calling: bwa_1,gatk_1,vcf_1');
  });

  it('finds a tab by the id it had before its draft got a row, also after a reload', () => {
    workflowDocuments.rename('draft-1', 'row-1');
    workflowDocuments.rename('row-1', 'row-2');
    expect(workflowDocuments.currentId('draft-1')).toBe('row-2');
    expect(workflowDocuments.currentId('row-2')).toBe('row-2');
    expect(workflowDocuments.currentId('other')).toBe('other');
    // A new editor (a reload) reads what this browser kept.
    workflowDocuments.reset();
    expect(workflowDocuments.currentId('draft-1')).toBe('row-2');
    expect(new WorkflowDocuments().currentId('draft-1')).toBe('row-2');
    localStorage.clear();
    workflowDocuments.reset();
    expect(workflowDocuments.currentId('draft-1')).toBe('draft-1');
  });

  it('applies on the tab it was made for after a draft of that tab got its cloud row', async () => {
    const { default: AIWorkflowModal } = await import('../components/modals/AIWorkflowModal');
    const apply = vi.fn();
    const draft = workflow('draft-1', 'Imported pipeline', ['qc_1']);
    const view = render(<AIWorkflowModal workflow={draft} onClose={() => undefined} onApplyWorkflow={apply} />);
    await askOnTheOpenTab('Fix it');
    // The draft's row is created while the answer is on its way: the tab goes on as the row.
    workflowDocuments.rename('draft-1', 'row-1');
    view.rerender(<AIWorkflowModal workflow={{ ...draft, id: 'row-1' }} onClose={() => undefined} onApplyWorkflow={apply} />);
    await answer([trimming]);
    fireEvent.click(screen.getByRole('button', { name: 'Apply Changes' }));
    expect(apply).toHaveBeenCalledTimes(1);
    expect(apply.mock.calls[0][0].nodes.map((item: WorkflowNode) => item.id)).toEqual(['qc_1', 'trim_1']);
  });
});

describe('the right dock gives the focus back to where it was opened from', () => {
  const flow = workflow('wf', 'Flow', []);
  function Dock() {
    const layout = useAtomValue(shellLayoutAtom);
    return <RightDock {...dockProps} dock={layout.rightDock} workflow={flow} applyWorkflow={vi.fn()} aiDrawerRef={() => undefined} />;
  }
  it('to the collaboration button when Escape closes the comments opened from its menu, which closed as they opened', async () => {
    // A session is on: the menu offers the comments.
    store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' });
    const { container } = render(
      <><header className="topbar"><CollabBadge currentWorkflowId="wf" /></header><Dock /></>,
    );
    const badge = container.querySelector<HTMLElement>('.collab-badge')!;
    badge.focus();
    fireEvent.click(badge);
    const item = screen.getByRole('menuitem', { name: 'Comments' });
    item.focus();
    fireEvent.click(item);
    expect(store.get(rightDockAtom)).toBe('comments');
    expect(item).not.toBeInTheDocument();
    store.set(collabSessionAtom, IDLE_COLLAB_SESSION);

    const field = await screen.findByRole('textbox', { name: 'New comment' });
    field.focus();
    fireEvent.keyDown(field, { key: 'Escape' });
    expect(store.get(rightDockAtom)).toBeNull();
    expect(badge).toHaveFocus();
  });

  it('to the control that held the focus when the panel opened, when it is still there', async () => {
    render(<><button type="button" onClick={() => openRightDock('runs')}>On the canvas</button><Dock /></>);
    const canvas = screen.getByRole('button', { name: 'On the canvas' });
    canvas.focus();
    fireEvent.click(canvas);
    // The Runs panel's code loads the first time it opens.
    const filter = await screen.findByRole('textbox', { name: 'Filter runs' });
    filter.focus();
    fireEvent.keyDown(filter, { key: 'Escape' });
    expect(store.get(rightDockAtom)).toBeNull();
    expect(canvas).toHaveFocus();
  });

  it('to the panel\'s own button when the focus was nowhere in particular', async () => {
    render(<><header className="topbar"><button type="button" className="runs-button">Runs</button></header><Dock /></>);
    (document.activeElement as HTMLElement | null)?.blur();
    act(() => openRightDock('runs'));
    const filter = await screen.findByRole('textbox', { name: 'Filter runs' });
    filter.focus();
    fireEvent.keyDown(filter, { key: 'Escape' });
    expect(screen.getByRole('button', { name: 'Runs' })).toHaveFocus();
  });
});

describe('the assistant\'s drawer leaves the canvas its minimum', () => {
  const observers = new Set<() => void>();
  class FakeResizeObserver {
    private readonly callback: () => void;
    constructor(callback: () => void) { this.callback = callback; }
    observe() { observers.add(this.callback); }
    unobserve() {}
    disconnect() { observers.delete(this.callback); }
  }
  function Shell() {
    const { layout, aiDrawerRef } = useShellLayout({ canvasEmpty: false });
    return (
      <RightDock
        {...dockProps}
        dock={layout.rightDock}
        assistantKept={layout.assistantKept}
        assistantMaxWidth={layout.assistantMaxWidth}
        workflow={workflow('wf', 'Flow', [])}
        applyWorkflow={vi.fn()}
        aiDrawerRef={aiDrawerRef}
      />
    );
  }
  function windowOf(width: number) {
    vi.stubGlobal('innerWidth', width);
    act(() => { window.dispatchEvent(new Event('resize')); });
    act(() => { for (const measure of observers) measure(); });
  }
  const drawer = () => document.querySelector<HTMLElement>('.ai-drawer')!;
  // What the canvas keeps beside the docks shown on the right and the left.
  const canvasLeft = () => {
    const layout = store.get(shellLayoutAtom);
    const left = layout.panels.find(panel => panel.placement === 'left' && !panel.collapsed)?.width ?? 0;
    return layout.bounds.windowWidth - RAIL_WIDTH - left - store.get(aiDrawerWidthAtom);
  };
  function dragDrawerEdgeTo(clientX: number) {
    fireEvent.mouseDown(document.querySelector('.ai-drawer-resize-handle')!, { clientX: 1000 });
    fireEvent.mouseMove(window, { clientX });
    fireEvent.mouseUp(window);
    act(() => { for (const measure of observers) measure(); });
  }

  beforeEach(() => {
    vi.stubGlobal('ResizeObserver', FakeResizeObserver);
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      const width = parseFloat(this.style.width) || 0;
      return { x: 0, y: 0, top: 0, left: 0, right: width, bottom: 0, width, height: 0, toJSON: () => ({}) } as DOMRect;
    });
  });
  afterEach(() => observers.clear());

  it('narrows a drawer widened in a 1920 px window when the window is 1200 px wide, and stores the narrower width', async () => {
    vi.stubGlobal('innerWidth', 1920);
    resetLayout(1920);
    render(<Shell />);
    act(() => openRightDock('ai'));
    await waitFor(() => expect(drawer()).toBeInTheDocument());
    act(() => { for (const measure of observers) measure(); });

    // Dragged as far as it goes: the canvas keeps 480 px.
    dragDrawerEdgeTo(-5000);
    expect(drawer().style.width).toBe(`${1920 - RAIL_WIDTH - MIN_CANVAS_WIDTH}px`);
    expect(canvasLeft()).toBe(MIN_CANVAS_WIDTH);

    windowOf(1200);
    expect(drawer().style.width).toBe('656px');
    expect(canvasLeft()).toBe(MIN_CANVAS_WIDTH);
    expect(localStorage.getItem('bionodulo.ai.drawerWidth')).toBe('656');
    // Back in a wide window it stays as the person last saw it.
    windowOf(1920);
    expect(drawer().style.width).toBe('656px');
  });

  it('opens a width stored in a wider window at what this window leaves', async () => {
    localStorage.setItem('bionodulo.ai.drawerWidth', '1536');
    vi.stubGlobal('innerWidth', 1200);
    resetLayout(1200);
    render(<Shell />);
    act(() => openRightDock('ai'));
    await waitFor(() => expect(drawer()).toBeInTheDocument());
    expect(drawer().style.width).toBe('656px');
  });

  it('stops beside a docked panel where the canvas would get less than its minimum', async () => {
    vi.stubGlobal('innerWidth', 1440);
    render(<Shell />);
    act(() => { openPanel('nodes'); openRightDock('ai'); });
    await waitFor(() => expect(drawer()).toBeInTheDocument());
    act(() => { for (const measure of observers) measure(); });

    dragDrawerEdgeTo(-5000);
    // Opened last, the assistant narrows Nodes to its least, and no further.
    expect(drawer().style.width).toBe(`${1440 - RAIL_WIDTH - MIN_CANVAS_WIDTH - 280}px`);
    expect(store.get(shellLayoutAtom).panels).toMatchObject([{ id: 'nodes', width: 280, collapsed: false }]);
    expect(canvasLeft()).toBe(MIN_CANVAS_WIDTH);
  });
});

describe('the panel resize handle', () => {
  const host = {} as PanelHostContext;
  const handle = () => screen.getByRole('separator', { name: 'Resize Runtime artifacts panel' });
  const frame = () => document.querySelector<HTMLElement>('.rail-panel-wrap')!;
  const values = () => ['aria-valuemin', 'aria-valuenow', 'aria-valuemax'].map(name => Number(handle().getAttribute(name)));

  it('steps from the width on screen, stops where the layout does, and never says more than its maximum', async () => {
    resetLayout(1280);
    store.set(panelWidthsAtom, { runtimeArtifacts: 620 });
    render(<PanelDock host={host} />);
    act(() => { openPanel('runtimeArtifacts'); openRightDock('runs'); });
    await screen.findByRole('button', { name: 'Refresh artifacts' });
    // 1216 beside the rail, less 480 of canvas and 380 of Runs: 356 of the 620 it asks for.
    expect(frame().style.width).toBe('356px');
    expect(values()).toEqual([280, 356, 356]);

    // The first press shows.
    fireEvent.keyDown(handle(), { key: 'ArrowLeft' });
    expect(frame().style.width).toBe('340px');
    expect(store.get(panelWidthsAtom).runtimeArtifacts).toBe(340);
    fireEvent.keyDown(handle(), { key: 'ArrowRight' });
    fireEvent.keyDown(handle(), { key: 'ArrowRight' });
    expect(frame().style.width).toBe('356px');
    expect(store.get(panelWidthsAtom).runtimeArtifacts).toBe(356);
    fireEvent.keyDown(handle(), { key: 'Home' });
    expect(values()).toEqual([280, 280, 356]);
    fireEvent.keyDown(handle(), { key: 'End' });
    expect(values()).toEqual([280, 356, 356]);

    // Alone on its side it may grow to the panel's widest, by key or by drag, and says so.
    act(() => closeRightDock('runs'));
    fireEvent.keyDown(handle(), { key: 'End' });
    expect(values()).toEqual([280, 620, 620]);
    fireEvent.keyDown(handle(), { key: 'Home' });
    fireEvent.mouseDown(handle(), { clientX: 300 });
    fireEvent.mouseMove(window, { clientX: 2000 });
    fireEvent.mouseUp(window);
    expect(values()).toEqual([280, 620, 620]);
  });
});

describe('the texts name the panels by their names', () => {
  type Tree = { [key: string]: string | Tree };
  const values = (tree: Tree): string[] => Object.values(tree).flatMap(value => (typeof value === 'string' ? [value] : values(value)));

  it.each([['en', en], ['es', es]] as const)('%s: a text that sends the user to a panel uses its title', (_name, locale) => {
    const word = (title: string) => new RegExp(`\\b${title}\\b`);
    expect(locale.console.actions.cloudInputNotVerified).toMatch(word(locale.panels.workspace));
    expect(locale.doctor.findings.emptyGraphDetail).toMatch(word(locale.panels.workspace));
    expect(locale.doctor.findings.emptyGraphDetail).toMatch(word(locale.panels.nodes));
    const oldNames = [
      /\bin Workspace\b/, /\bWorkspace panel\b/i, /\bfrom the workspace\b/i, /\bopen the (fuzzy )?node library\b/i,
      /\ben Espacio de trabajo\b/, /\bdesde el espacio de trabajo\b/i, /\babre la biblioteca de nodos\b/i, /\bbiblioteca difusa de nodos\b/i,
    ];
    expect(values(locale as unknown as Tree).filter(text => oldNames.some(name => name.test(text)))).toEqual([]);
  });
});
