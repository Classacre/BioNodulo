import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import linuxOnly from '../../../tests/fixtures/linux_only_steps.json';
import type { RunOptions } from '../api/runs';
import { graphIssuesAtom, issueSourcesAtom } from '../features/issues/issuesStore';
import { passesSheetGate } from '../features/issues/sheetGate';
import { RUN_GATE_TOAST_ID } from '../features/issues/useRunGate';
import { activeModalAtom, type ModalArgs } from '../features/modals/modalRegistry';
import { runFeedback } from '../features/runFeedback/runFeedback';
import { submitWorkflowRun, type RunRequest, type RunSubmissionHost } from '../features/runs/runSubmission';
import { setLanguage } from '../i18n';
import { setSetting } from '../settings/store';
import { openPanelsAtom } from '../state/layoutAtoms';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { runQuestionOpenAtom } from '../state/runAtoms';
import { setRuns } from '../state/runs';
import type { ObjectInfo, ResolveReport, RunRecord, Workflow } from '../types';
// A press loads these when it is first refused, first lacks a tool, first goes to the cloud
// and first reports a dry run. They are loaded here: a question that comes later than a case
// waits for it stays unanswered, and while a press waits for its answer no other is taken.
import '../features/issues/gateRefusal';
import '../features/issues/toolsGate';
import '../features/runs/hostedInputs';
import '../utils/redaction';

const install = vi.hoisted(() => ({ environment: vi.fn(async () => true) }));
vi.mock('../hooks/workflow/useDependencyInstall', async importOriginal => ({
  ...await importOriginal<typeof import('../hooks/workflow/useDependencyInstall')>(),
  installWorkflowEnvironment: install.environment,
}));
const locate = vi.hoisted(() => ({ locateNode: vi.fn(async () => true) }));
vi.mock('../features/issues/locateNode', async importOriginal => ({
  ...await importOriginal<typeof import('../features/issues/locateNode')>(),
  locateNode: locate.locateNode,
}));
const dialogs = vi.hoisted(() => ({ promptDialog: vi.fn(async () => '') }));
vi.mock('../state/dialogs', async importOriginal => ({
  ...await importOriginal<typeof import('../state/dialogs')>(),
  promptDialog: dialogs.promptDialog,
}));

const store = getDefaultStore();

const objectInfo: ObjectInfo = {
  reader: { id: 'reader', display_name: 'Reader', category: 'IO', return_types: ['FASTQ'], return_names: ['reads'] },
  fastp: {
    id: 'fastp', display_name: 'fastp', category: 'QC',
    input_types: { required: { reads: { type: 'FASTQ' } } }, return_types: ['FASTQ'], return_names: ['trimmed'],
  },
};

let workflowCount = 0;
/** Reader, fastp fed by it (or not), and a second fastp nothing feeds; a fresh id each time, as "Run anyway" is kept per workflow. */
function flow({ linked = true, loose = false } = {}): Workflow {
  workflowCount += 1;
  return {
    id: `wf-gate-${workflowCount}`, version: '2.0', app: 'bionodulo', name: 'Gate', description: '', outputs: {},
    nodes: [
      { id: 'src', type: 'reader', position: [0, 0], params: {} },
      { id: 'trim', type: 'fastp', position: [300, 0], params: {} },
      ...(loose ? [{ id: 'spare', type: 'fastp', position: [300, 300] as [number, number], params: {} }] : []),
    ],
    edges: linked ? [{ id: 'e1', from: { node: 'src', output: 'reads' }, to: { node: 'trim', input: 'reads' } }] : [],
  };
}

const MISSING: ResolveReport = {
  missing_nodes: [], missing_packages: [], missing_r_packages: [], required_packages: ['fastp'], errors: [],
  missing_executables: [{ name: 'fastp', conda_package: 'fastp', node_types: ['fastp'], message: '' }],
  env_id: 'env-1', env_ready: false, execution_ready: false, installable: true, has_issues: true, summary: '',
};
const READY: ResolveReport = { ...MISSING, missing_executables: [], env_ready: true, execution_ready: true, has_issues: false };

function host(patch: Partial<RunSubmissionHost> = {}) {
  let count = 0;
  const submit = vi.fn(async (_wf: Workflow, options: RunOptions): Promise<RunRecord> => {
    count += 1;
    return { run_id: `gate-${workflowCount}-${count}`, status: 'pending', workflow_name: options.name } as RunRecord;
  });
  const value = {
    editorMode: false,
    objectInfo,
    validate: vi.fn(async () => ({ valid: true, errors: [] })),
    resolve: vi.fn(async (): Promise<ResolveReport | null> => MISSING),
    submit,
    cloudRuns: { poll: vi.fn(), rememberSource: vi.fn(), reconcileSubmission: vi.fn() },
    ...patch,
  };
  return value as RunSubmissionHost & { submit: typeof submit; resolve: typeof value.resolve };
}

const press = (request: Partial<RunRequest> & { workflow: Workflow }, h: RunSubmissionHost) => submitWorkflowRun({ mode: 'local', ...request }, h);

/** Waits for the missing-tools question and answers it. */
async function answer(choice: 'install' | 'runAnyway' | 'cancel'): Promise<ModalArgs['missingTools']> {
  await vi.waitFor(() => expect(store.get(activeModalAtom)?.id).toBe('missingTools'));
  // The press waits for the person, not for the engine: the Run button shows no spinner meanwhile.
  expect(store.get(runQuestionOpenAtom)).toBe(true);
  const question = store.get(activeModalAtom)?.args as ModalArgs['missingTools'];
  question.onChoice(choice);
  expect(store.get(runQuestionOpenAtom)).toBe(false);
  store.set(activeModalAtom, null);
  return question;
}

beforeEach(async () => {
  await setLanguage('en');
  install.environment.mockClear();
  locate.locateNode.mockClear();
  setSetting('bionodulo.dependencies.installOnRun', false);
});

afterEach(() => {
  runFeedback.reset();
  dismissAllNotifications();
  setRuns([]);
  store.set(openPanelsAtom, []);
  store.set(activeModalAtom, null);
  store.set(graphIssuesAtom, { workflowId: null, issues: [] });
  store.set(issueSourcesAtom, { workflow: null, objectInfo: {}, resolveReport: null, localHost: false, hostChecks: false });
});

describe('the run gate', () => {
  it('sends nothing while an input is unconnected: it opens Issues and says how many to fix', async () => {
    const h = host();
    const workflow = flow({ linked: false });

    await press({ workflow }, h);

    expect(h.submit).not.toHaveBeenCalled();
    expect(h.validate).not.toHaveBeenCalled();
    expect(store.get(openPanelsAtom)).toContain('issues');
    expect(getNotificationsSnapshot().map(toast => [toast.id, toast.tone, toast.title]))
      .toEqual([[RUN_GATE_TOAST_ID, 'warning', 'Fix 1 issue before running']]);
    // The message names the first problem and offers to show it.
    const gate = getNotificationsSnapshot()[0];
    expect(gate.message).toBe('fastp: Connect Reads');
    expect(gate.actions.map(action => action.label)).toEqual(['Locate']);
    gate.actions[0].onClick(gate.id);
    expect(locate.locateNode).toHaveBeenCalledWith({ nodeId: 'trim', path: undefined });
    // The list the panel shows is the one the gate read.
    expect(store.get(graphIssuesAtom)).toMatchObject({ workflowId: workflow.id, issues: [{ nodeId: 'trim', input: 'reads' }] });

    // A second refused press updates the same message.
    await press({ workflow: { ...workflow, nodes: [...workflow.nodes, { id: 'more', type: 'fastp', position: [0, 0], params: {} }] } }, h);
    expect(getNotificationsSnapshot().map(toast => toast.title)).toEqual(['Fix 2 issues before running']);
    expect(getNotificationsSnapshot()[0].message).toBe('fastp: Connect Reads\nand 1 more');
  });

  it('stops every way of running at a blocker, and Run selected only at one it runs', async () => {
    const workflow = flow({ loose: true });
    for (const request of [{ mode: 'cloud' as const }, { dryRun: true }, { samples: [{ workflow, name: 'A', parameters: {} }] }]) {
      const h = host();
      await press({ workflow, ...request }, h);
      expect(h.submit, JSON.stringify(Object.keys(request))).not.toHaveBeenCalled();
    }

    const selected = host({ resolve: vi.fn(async () => READY) });
    await press({ workflow, targetNodes: ['trim'] }, selected);
    expect(selected.submit).toHaveBeenCalledOnce();
    await press({ workflow, targetNodes: ['spare'] }, selected);
    expect(selected.submit).toHaveBeenCalledOnce();
  });

  it('checks each row of a sample sheet as it will run', () => {
    const base = flow({ linked: false });
    const filled = flow();
    expect(passesSheetGate({ workflow: base, samples: [{ workflow: filled }] }, objectInfo)).toBe(true);
    expect(passesSheetGate({ workflow: filled, samples: [{ workflow: filled }, { workflow: base }] }, objectInfo)).toBe(false);
  });

  it('asks once about missing tools before a local run; Cancel sends nothing', async () => {
    const h = host();
    const pressed = press({ workflow: flow() }, h);
    const question = await answer('cancel');
    await pressed;

    expect(question).toMatchObject({ tools: ['fastp'], installable: true });
    expect(h.submit).not.toHaveBeenCalled();
  });

  it('runs anyway when asked to, and does not ask again for that workflow and environment', async () => {
    const h = host();
    const workflow = flow();
    const first = press({ workflow }, h);
    await answer('runAnyway');
    await first;
    expect(h.submit).toHaveBeenCalledOnce();

    await press({ workflow }, h);
    expect(h.submit).toHaveBeenCalledTimes(2);
    expect(store.get(activeModalAtom)).toBeNull();

    // Other tools (another environment) are asked about again.
    h.resolve.mockResolvedValue({ ...MISSING, env_id: 'env-2' });
    const third = press({ workflow }, h);
    await answer('cancel');
    await third;
    expect(h.submit).toHaveBeenCalledTimes(2);
  });

  it('installs and then runs, and runs nothing when the install does not leave the tools ready', async () => {
    const h = host();
    h.resolve.mockResolvedValueOnce(MISSING).mockResolvedValueOnce(READY);
    const pressed = press({ workflow: flow() }, h);
    await answer('install');
    await pressed;
    expect(install.environment).toHaveBeenCalledOnce();
    expect(h.submit).toHaveBeenCalledOnce();

    const failing = host();
    install.environment.mockResolvedValueOnce(false);
    const again = press({ workflow: flow() }, failing);
    await answer('install');
    await again;
    expect(failing.submit).not.toHaveBeenCalled();
    expect(store.get(openPanelsAtom)).toContain('issues');
  });

  it('looks again after an install that failed, and asks with what the solver refused for this Mac', async () => {
    const own: ResolveReport = { ...MISSING, own_platform: 'osx-arm64', refused_tools: [] };
    const refused: ResolveReport = { ...own, installable: false, refused_tools: [['fastp 0.24.0']] };
    const resolve = vi.fn<RunSubmissionHost['resolve']>().mockResolvedValueOnce(own).mockResolvedValue(refused);
    const h = host({ resolve });
    install.environment.mockResolvedValueOnce(false);
    const workflow = flow();
    const first = press({ workflow }, h);
    expect(await answer('install')).toMatchObject({ installable: true, unproven: true, refused: [] });
    await first;
    expect(resolve).toHaveBeenCalledTimes(2);

    // The setting to install without asking does not try the same again.
    setSetting('bionodulo.dependencies.installOnRun', true);
    const second = press({ workflow }, h);
    expect(await answer('cancel')).toMatchObject({ tools: ['fastp 0.24.0'], installable: false, refused: [['fastp 0.24.0']] });
    await second;
    expect(install.environment).toHaveBeenCalledOnce();
    expect(h.submit).not.toHaveBeenCalled();
  });

  describe('with a step that this Mac cannot run', () => {
    const stopped = [{ node_id: 'src', node_type: 'reader', reason: linuxOnly.reason, message: linuxOnly.message }];
    const before: ResolveReport = { ...MISSING, own_platform: 'osx-arm64', linux_only_steps: stopped, rest_ready: false };
    const after: ResolveReport = { ...READY, execution_ready: false, installable: false, has_issues: true, linux_only_steps: stopped, rest_ready: true };
    const named = [{ title: 'Reader', message: { key: 'issues.tools.linuxOnlySandbox' } }];

    it('names it apart from the tools, and runs the rest once they are installed', async () => {
      const h = host({ resolve: vi.fn<RunSubmissionHost['resolve']>().mockResolvedValueOnce(before).mockResolvedValue(after) });
      const workflow = flow();
      const pressed = press({ workflow }, h);
      expect(await answer('install')).toMatchObject({ tools: ['fastp'], installable: true, linuxOnly: named });
      await pressed;
      expect(h.submit).toHaveBeenCalledOnce();

      // The person knows: the next press runs.
      await press({ workflow }, h);
      expect(h.submit).toHaveBeenCalledTimes(2);
      expect(store.get(activeModalAtom)).toBeNull();
    });

    it('asks about it alone when all tools are installed, and again once another such step is there', async () => {
      const resolve = vi.fn<RunSubmissionHost['resolve']>().mockResolvedValue(after);
      const h = host({ resolve });
      const workflow = flow();
      const first = press({ workflow }, h);
      expect(await answer('runAnyway')).toMatchObject({ tools: [], installable: false, linuxOnly: named });
      await first;
      expect(h.submit).toHaveBeenCalledOnce();

      // The environment of a Mac is the same with one more of them.
      resolve.mockResolvedValue({ ...after, linux_only_steps: [...stopped, { ...stopped[0], node_id: 'trim' }] });
      const second = press({ workflow }, h);
      expect((await answer('cancel')).linuxOnly).toHaveLength(2);
      await second;
      expect(h.submit).toHaveBeenCalledOnce();
    });

    it('tells the person after an installation that nobody was asked about', async () => {
      setSetting('bionodulo.dependencies.installOnRun', true);
      const h = host({ resolve: vi.fn<RunSubmissionHost['resolve']>().mockResolvedValueOnce(before).mockResolvedValue(after) });
      const pressed = press({ workflow: flow() }, h);
      expect(await answer('cancel')).toMatchObject({ tools: [], installable: false, linuxOnly: named });
      await pressed;
      expect(install.environment).toHaveBeenCalledOnce();
      expect(h.submit).not.toHaveBeenCalled();
    });

    it('does not start a run that no one pressed', async () => {
      const h = host({ resolve: vi.fn(async () => after) });
      await press({ workflow: flow(), trigger: 'auto' }, h);
      expect(h.submit).not.toHaveBeenCalled();
      expect(store.get(activeModalAtom)).toBeNull();
    });
  });

  it('installs without asking when the setting says so, and asks when it is off', async () => {
    setSetting('bionodulo.dependencies.installOnRun', true);
    const h = host();
    h.resolve.mockResolvedValueOnce(MISSING).mockResolvedValueOnce(READY);
    await press({ workflow: flow() }, h);
    expect(install.environment).toHaveBeenCalledOnce();
    expect(h.submit).toHaveBeenCalledOnce();
    expect(store.get(activeModalAtom)).toBeNull();

    setSetting('bionodulo.dependencies.installOnRun', false);
    const asked = host();
    const pressed = press({ workflow: flow() }, asked);
    await answer('cancel');
    await pressed;
    expect(install.environment).toHaveBeenCalledOnce();
  });

  it('asks nothing about tools for a cloud run, a dry run or a selection', async () => {
    const workflow = flow();
    const cloud = host({ editorMode: true, submit: vi.fn(async () => ({ run_id: 'c1', status: 'pending', cloud: true } as unknown as RunRecord)) });
    await press({ workflow, mode: 'cloud' }, cloud);
    const dry = host({ submit: vi.fn(async () => ({ run_id: 'plan', status: 'dry_run', execution_order: [] } as unknown as RunRecord)) });
    await press({ workflow, dryRun: true }, dry);
    const selection = host();
    await press({ workflow, targetNodes: ['trim'] }, selection);

    for (const h of [cloud, dry, selection]) {
      expect(h.resolve).not.toHaveBeenCalled();
      expect(h.submit).toHaveBeenCalledOnce();
    }
    expect(store.get(activeModalAtom)).toBeNull();
  });

  it('refuses a run no one pressed at a blocker without opening, pulsing or saying anything', async () => {
    const h = host();
    const workflow = flow({ linked: false });
    const animate = vi.fn();
    const port = document.createElement('div');
    port.className = 'bio-handle';
    port.dataset.issue = 'true';
    port.animate = animate as unknown as HTMLElement['animate'];
    document.body.append(port);
    store.set(openPanelsAtom, ['nodes']);
    try {
      await press({ workflow, trigger: 'auto' }, h);
      await new Promise(resolve => requestAnimationFrame(() => resolve(null)));

      expect(h.submit).not.toHaveBeenCalled();
      expect(h.validate).not.toHaveBeenCalled();
      expect(store.get(openPanelsAtom)).toEqual(['nodes']);
      expect(getNotificationsSnapshot()).toEqual([]);
      expect(animate).not.toHaveBeenCalled();
      // The Issues count still knows why it did not run.
      expect(store.get(graphIssuesAtom)).toMatchObject({ workflowId: workflow.id, issues: [{ nodeId: 'trim', input: 'reads' }] });

      // A press of Run on the same workflow does open Issues and point at the port.
      await press({ workflow }, h);
      await new Promise(resolve => requestAnimationFrame(() => resolve(null)));
      expect(store.get(openPanelsAtom)).toContain('issues');
      expect(animate).toHaveBeenCalled();
    } finally {
      port.remove();
    }
  });

  it('asks nothing about missing tools for a run no one pressed, and skips it', async () => {
    const h = host();
    const workflow = flow();
    store.set(openPanelsAtom, ['nodes']);

    await press({ workflow, trigger: 'auto' }, h);

    expect(h.resolve).toHaveBeenCalledOnce();
    expect(store.get(activeModalAtom)).toBeNull();
    expect(install.environment).not.toHaveBeenCalled();
    expect(h.submit).not.toHaveBeenCalled();
    expect(store.get(openPanelsAtom)).toEqual(['nodes']);

    // Once Run anyway was chosen for this workflow and environment, it runs.
    const pressed = press({ workflow }, h);
    await answer('runAnyway');
    await pressed;
    await press({ workflow, trigger: 'auto' }, h);
    expect(h.submit).toHaveBeenCalledTimes(2);
    expect(store.get(activeModalAtom)).toBeNull();
  });

  it('installs for a run no one pressed only when the setting says so, and does not retry a failed install', async () => {
    setSetting('bionodulo.dependencies.installOnRun', true);
    const h = host();
    h.resolve.mockResolvedValueOnce(MISSING).mockResolvedValueOnce(READY);
    await press({ workflow: flow(), trigger: 'auto' }, h);
    expect(install.environment).toHaveBeenCalledOnce();
    expect(h.submit).toHaveBeenCalledOnce();

    const failing = host();
    const workflow = flow();
    store.set(openPanelsAtom, ['nodes']);
    install.environment.mockResolvedValueOnce(false);
    await press({ workflow, trigger: 'auto' }, failing);
    expect(install.environment).toHaveBeenCalledTimes(2);
    expect(failing.submit).not.toHaveBeenCalled();
    expect(store.get(openPanelsAtom)).toEqual(['nodes']);

    // The next edit does not start the failed install again; a press of Run does.
    await press({ workflow, trigger: 'auto' }, failing);
    expect(install.environment).toHaveBeenCalledTimes(2);
    expect(store.get(activeModalAtom)).toBeNull();
    failing.resolve.mockResolvedValueOnce(MISSING).mockResolvedValueOnce(READY);
    await press({ workflow }, failing);
    expect(install.environment).toHaveBeenCalledTimes(3);
    expect(failing.submit).toHaveBeenCalledOnce();
  });

  it('sends nothing when the tools could not be checked', async () => {
    const h = host({ resolve: vi.fn(async () => null) });
    await press({ workflow: flow() }, h);
    expect(h.submit).not.toHaveBeenCalled();
    expect(getNotificationsSnapshot().map(toast => toast.title)).toEqual(['Could not check workflow dependencies. Try again before running.']);
  });

  it('brings the first blocker into view when the canvas beside Issues does not show it', async () => {
    await press({ workflow: flow({ linked: false }) }, host());
    // Nothing is drawn where the canvas would show it.
    await vi.waitFor(() => expect(locate.locateNode).toHaveBeenCalledWith({ nodeId: 'trim', path: undefined }));
  });

  it('leaves the view alone when the first blocker is in sight', async () => {
    const box = (left: number, top: number, width: number, height: number) => () => new DOMRect(left, top, width, height);
    const canvas = Object.assign(document.createElement('div'), { className: 'workflow-canvas-host' });
    canvas.getBoundingClientRect = box(0, 0, 1000, 800);
    const node = Object.assign(document.createElement('div'), { className: 'react-flow__node' });
    node.dataset.id = 'trim';
    // Right of the Issues panel, which lies over the canvas's left side in a narrow window.
    node.getBoundingClientRect = box(500, 200, 220, 120);
    document.body.append(canvas, node);
    // What earlier presses asked for is done before this one.
    await new Promise(resolve => setTimeout(resolve, 200));
    locate.locateNode.mockClear();
    try {
      await press({ workflow: flow({ linked: false }) }, host());
      await new Promise(resolve => setTimeout(resolve, 200));
      expect(locate.locateNode).not.toHaveBeenCalled();
    } finally {
      canvas.remove();
      node.remove();
    }
  });

  it('asks about an environment that is installed but not ready as such', async () => {
    const h = host({ resolve: vi.fn(async () => ({ ...MISSING, missing_executables: [], required_packages: [], env_ready: true, has_issues: false })) });
    const sent = press({ workflow: flow() }, h);
    const question = await answer('cancel');
    await sent;
    expect([question.tools, question.environmentPresent]).toEqual([[], true]);
  });
});
