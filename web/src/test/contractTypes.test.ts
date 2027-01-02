// The editor reads each website answer the contract describes (contract/index.ts)
// as the contract's example of it (contract/fixtures) says the website sends
// it. The types the client is written against are the contract's own, so tsc
// checks the code; this checks the examples against what the code does.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  CloudFilePage,
  CollabJoin,
  CollabToken,
  Credits,
  Me,
  PresignResponse,
  RunCancelled,
  RunSnapshot,
  RunSubmitted,
  RunSummary,
  UploadKey,
  UploadKeyList,
  WorkflowRow,
  WorkflowSaved,
  WorkflowSummary,
} from '@bionodulo/contract';
import {
  cancelCloudRun,
  cloudWorkflowRevision,
  getCloudCredits,
  getCloudRunForPolling,
  getCollabClientToken,
  getCurrentUser,
  listCloudRunSummaries,
  listCloudWorkflows,
  presignCloudUpload,
  rowToWorkflow,
  saveCloudWorkflow,
  submitCloudRun,
  workflowDefinition,
} from '../api/website';
import { finishUpload } from '../api/cloudFiles';
import { listCloudFiles, verifyCloudUploads } from '../api/cloudFileList';
import { joinCloudInvite, renewGuestRoom } from '../collab/cloudInvite';
import { stableJson } from '../utils/stableJson';

function fixture<T>(model: string): T {
  return JSON.parse(readFileSync(resolve(process.cwd(), '../contract/fixtures', `${model}.json`), 'utf-8')) as T;
}

const envelope = (data: unknown) => ({ success: true, data });

/** The website answers every request with `body`; the requests are kept. */
function website(body: unknown) {
  const fetchMock = vi.fn(async () => Response.json(body));
  vi.stubGlobal('fetch', fetchMock);
  return {
    sent: () => fetchMock.mock.calls.map(([url, init]) => ({
      url: String(url), method: (init as RequestInit | undefined)?.method ?? 'GET',
      body: (init as RequestInit | undefined)?.body ? JSON.parse(String((init as RequestInit).body)) : undefined,
    })),
  };
}

beforeEach(() => { vi.unstubAllGlobals(); });
afterEach(() => { vi.unstubAllGlobals(); });

describe('the editor reads the website as the contract describes it', () => {
  it('reads a run snapshot, answered bare, with what it records and who submitted it', async () => {
    const snapshot = fixture<RunSnapshot>('RunSnapshot');
    website(snapshot);
    const read = await getCloudRunForPolling(snapshot.id, new AbortController().signal);
    expect(read).toMatchObject({
      id: snapshot.id, status: snapshot.status, logs: snapshot.logs, logsLength: snapshot.logsLength,
      mine: snapshot.mine, workflowId: snapshot.workflowId,
    });
    expect(read.workflowContext).toEqual(snapshot.workflowContext);
  });

  it('reads the team\'s run summaries', async () => {
    const summary = fixture<RunSummary>('RunSummary');
    website(envelope([summary]));
    await expect(listCloudRunSummaries()).resolves.toEqual([summary]);
  });

  it('reads the team\'s files, a page at a time', async () => {
    const page = fixture<CloudFilePage>('CloudFilePage');
    website(page);
    await expect(listCloudFiles()).resolves.toEqual({ files: page.data, truncated: page.truncated });
  });

  it('reads the signed-in account, the credit balance answered bare, and the workflow list', async () => {
    const me = fixture<Me>('Me');
    website(envelope(me));
    await expect(getCurrentUser()).resolves.toEqual(me);

    const credits = fixture<Credits>('Credits');
    website(credits);
    await expect(getCloudCredits()).resolves.toEqual({
      remaining: credits.remaining, monthlyCredits: credits.monthlyCredits, usedCredits: credits.usedCredits, plan: credits.plan,
      assistant: credits.assistant,
    });

    const summary = fixture<WorkflowSummary>('WorkflowSummary');
    website(envelope([summary]));
    await expect(listCloudWorkflows()).resolves.toEqual([summary]);
  });

  it('opens a saved workflow at its revision, and stores the same document back', async () => {
    const row = fixture<WorkflowRow>('WorkflowRow');
    const workflow = rowToWorkflow(row);
    expect(workflow).toMatchObject({ id: row.id, name: row.name, nodes: row.definition.nodes, edges: row.definition.edges });
    expect(cloudWorkflowRevision(workflow)).toBe(row.updatedAt);
    // Every field the row holds is stored back as it was; the editor adds only empty lists it fills in.
    const { id: _id, name: _name, description: _description, ...stored } = row.definition;
    const written = workflowDefinition(workflow);
    expect(written).toMatchObject(stored);
    expect(stableJson(written.nodes)).toBe(stableJson(stored.nodes));

    const saved = fixture<WorkflowSaved>('WorkflowSaved');
    const requests = website(envelope(saved));
    await expect(saveCloudWorkflow(workflow, { expectedUserId: 'u', expectedTeamId: 't', expectedUpdatedAt: row.updatedAt }))
      .resolves.toEqual(saved);
    expect(requests.sent()[0]).toMatchObject({
      url: `/api/workflows/${row.id}`, method: 'PUT', body: { name: row.name, expectedUpdatedAt: row.updatedAt },
    });
  });

  it('submits a run with the revision it names, and cancels it', async () => {
    const submitted = fixture<RunSubmitted>('RunSubmitted');
    const requests = website(envelope(submitted));
    await expect(submitCloudRun('wf', { resourceProfile: 'small' }, undefined, undefined, '2026-11-20T09:14:31.512Z'))
      .resolves.toEqual(submitted);
    expect(requests.sent()[0]).toMatchObject({
      url: '/api/runs', method: 'POST',
      body: { workflowId: 'wf', resourceProfile: 'small', expectedWorkflowUpdatedAt: '2026-11-20T09:14:31.512Z' },
    });

    const cancelled = fixture<RunCancelled>('RunCancelled');
    website(envelope(cancelled));
    await expect(cancelCloudRun(cancelled.runId)).resolves.toEqual(cancelled);
  });

  it('presigns an upload and marks it ready', async () => {
    const presigned = fixture<PresignResponse>('PresignResponse');
    website(envelope(presigned));
    await expect(presignCloudUpload('reads.fastq.gz', 'application/gzip', 1)).resolves.toEqual(presigned);

    const key = fixture<UploadKey>('UploadKey');
    const requests = website(envelope(key));
    await expect(finishUpload(key.key)).resolves.toEqual(key);
    expect(requests.sent()[0]).toEqual({ url: '/api/files/complete', method: 'POST', body: key });
  });

  it('checks a run\'s uploads by key', async () => {
    const verified = fixture<UploadKeyList>('UploadKeyList');
    const requests = website(envelope(verified));
    await expect(verifyCloudUploads(verified.keys)).resolves.toEqual(new Set(verified.keys));
    expect(requests.sent()).toEqual([{ url: '/api/files/verify', method: 'POST', body: verified }]);
  });

  it('takes a room token, and a guest\'s invitation and renewal credential', async () => {
    const token = fixture<CollabToken>('CollabToken');
    website(envelope(token));
    await expect(getCollabClientToken('wf')).resolves.toEqual(token);

    const join = fixture<CollabJoin>('CollabJoin');
    website(envelope(join));
    const { session, workflow } = await joinCloudInvite('bni_example');
    expect(workflow).toEqual(join.workflow);
    expect(session).toMatchObject({ member: false, role: join.role, room: join.room, renewalToken: join.renewalToken });

    website(envelope({ ...token, renewalToken: 'bns_next' }));
    await expect(renewGuestRoom(session)).resolves.toMatchObject({ token: token.token, renewalToken: 'bns_next' });
  });
});
