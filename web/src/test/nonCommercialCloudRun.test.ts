// A step whose program may be used for research that is not paid for does not
// go to BioNodulo's paid cloud: the press is refused with one sentence naming
// the step, and nothing is sent. The same workflow still runs on this computer,
// where that license belongs to whoever has it. The website refuses such a
// submission too (SITE apps/web/lib/jobs/non-commercial-nodes.ts).
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { RunOptions } from '../api/runs';
import { nonCommercialSteps, passesLicenseGate } from '../features/issues/useRunGate';
import { submitWorkflowRun, type RunRequest, type RunSubmissionHost } from '../features/runs/runSubmission';
import { setLanguage } from '../i18n';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import type { ObjectInfo, ResolveReport, RunRecord, Workflow } from '../types';
// The press loads the words when it is first refused for a license; loaded here
// so the refusal has them while the test looks.
import '../features/runs/cloudRunTrouble';

const REASON = 'the General Hospital Corporation licenses for non-commercial research or academic purposes only, and the cloud of BioNodulo is paid for';

const objectInfo: ObjectInfo = {
  reader: { id: 'reader', display_name: 'Reader', category: 'IO', return_types: ['FASTQ'], return_names: ['reads'] },
  crispresso2: {
    id: 'crispresso2', display_name: 'CRISPRESSO2', category: 'CRISPR', non_commercial: REASON,
    input_types: { required: { r1: { type: 'FASTQ' } } }, return_types: ['HTML_REPORT'], return_names: ['report'],
  },
  fastp: { id: 'fastp', display_name: 'fastp', category: 'QC', return_types: ['FASTQ'], return_names: ['trimmed'] },
};

let count = 0;
/** Reader -> the step named by `type`, optionally inside a subgraph or muted. */
function flow({ type = 'crispresso2', inside = false, muted = false } = {}): Workflow {
  count += 1;
  const step = { id: 'editing', type, position: [300, 0] as [number, number], params: {}, ...(muted ? { ui: { muted: true } } : {}) };
  const nodes = inside
    ? [{ id: 'group', type: 'subgraph', position: [0, 0] as [number, number], params: { workflow: { nodes: [step], edges: [] } } }]
    : [{ id: 'src', type: 'reader', position: [0, 0] as [number, number], params: {} }, step];
  const edges = inside ? [] : [{ id: 'e1', from: { node: 'src', output: 'reads' }, to: { node: 'editing', input: 'r1' } }];
  return { id: `wf-nc-${count}`, version: '2.0', app: 'bionodulo', name: 'Editing', description: '', outputs: {}, nodes, edges };
}

const READY: ResolveReport = {
  missing_nodes: [], missing_packages: [], missing_r_packages: [], required_packages: [], errors: [],
  missing_executables: [], env_id: 'env-1', env_ready: true, execution_ready: true, installable: true,
  has_issues: false, summary: '',
};

function host(patch: Partial<RunSubmissionHost> = {}) {
  const submit = vi.fn(async (_wf: Workflow, options: RunOptions): Promise<RunRecord> =>
    ({ run_id: `nc-${count}`, status: 'pending', workflow_name: options.name } as RunRecord));
  return { editorMode: false, objectInfo, validate: vi.fn(async () => ({ valid: true, errors: [] })),
    resolve: vi.fn(async (): Promise<ResolveReport | null> => READY), submit,
    cloudRuns: { poll: vi.fn(), rememberSource: vi.fn(), reconcileSubmission: vi.fn() },
    ...patch } as RunSubmissionHost & { submit: typeof submit };
}

const press = (request: Partial<RunRequest> & { workflow: Workflow }, h: RunSubmissionHost) =>
  submitWorkflowRun({ mode: 'local', ...request }, h);
const said = () => getNotificationsSnapshot().map(note => `${note.title}. ${note.message ?? ''}`.trim());

beforeEach(async () => {
  await setLanguage('en');
  dismissAllNotifications();
});

describe('a step that may not be paid for', () => {
  it('is found in the workflow, in a subgraph too, and not when it does not run', () => {
    expect(nonCommercialSteps(flow(), objectInfo)).toEqual([
      { nodeId: 'editing', title: 'CRISPRESSO2', reason: REASON },
    ]);
    expect(nonCommercialSteps(flow({ inside: true }), objectInfo)[0].nodeId).toBe('group/editing');
    expect(nonCommercialSteps(flow({ muted: true }), objectInfo)).toEqual([]);
    expect(nonCommercialSteps(flow({ type: 'fastp' }), objectInfo)).toEqual([]);
  });

  it('stops a cloud run with one sentence and sends nothing', async () => {
    const cloud = host({ editorMode: true });

    const started = await press({ workflow: flow(), mode: 'cloud' }, cloud);

    expect(started).toEqual([]);
    expect(cloud.submit).not.toHaveBeenCalled();
    expect(said()).toEqual([
      'This workflow cannot run in the cloud. CRISPRESSO2 uses a program that ' +
      `${REASON}. Run the workflow on this computer instead, where that license is yours.`,
    ]);
  });

  it('says nothing and sends nothing for a run no one pressed', async () => {
    const cloud = host({ editorMode: true });

    expect(await press({ workflow: flow(), mode: 'cloud', trigger: 'auto' }, cloud)).toEqual([]);
    expect(cloud.submit).not.toHaveBeenCalled();
    expect(said()).toEqual([]);
    expect(await passesLicenseGate({ workflow: flow({ type: 'fastp' }), trigger: 'auto' }, objectInfo)).toBe(true);
  });

  it('runs on this computer as it always did', async () => {
    const local = host();

    const started = await press({ workflow: flow() }, local);

    expect(local.submit).toHaveBeenCalledOnce();
    expect(started).toHaveLength(1);
    expect(said()).toEqual([]);
  });
});
