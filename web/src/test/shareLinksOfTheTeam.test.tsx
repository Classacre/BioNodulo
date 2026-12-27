// The Share dialog of the hosted editor: the links of a workflow that still
// work, who made them, and cancelling one. The website behind it is a
// stand-in that keeps the links and writes down every request.

import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CloudInviteListed } from '../collab/cloudInvite';
import ShareDialog from '../collab/ShareDialog';
import { setLanguage } from '../i18n';
import { collabSessionAtom, IDLE_COLLAB_SESSION, type CollabSessionState } from '../state/collabSession';
import { getDialogSnapshot, resolveDialog } from '../state/dialogs';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { installTestCommands, type TestCommands } from './helpers/commands';

vi.mock('../collab/config', () => ({ COLLAB_TRANSPORT: 'cloud', CLOUD_COLLAB_HOST: 'rooms.example', ROOM_PROTOCOL: 2 }));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));

const WORKFLOW = '00000000-0000-4000-8000-000000000001';
const DAY = 24 * 3600_000;
const inDays = (days: number) => new Date(Date.now() + days * DAY).toISOString();
const dayOf = (iso: string, language = 'en') => new Intl.DateTimeFormat(language, { dateStyle: 'long' }).format(new Date(iso));
const END = inDays(30);

const link = (id: string, more: Partial<CloudInviteListed> = {}): CloudInviteListed => ({
  id, role: 'editor', useCount: 0, maxUses: null, expiresAt: END, revokedAt: null, madeBy: { name: 'Ada Lovelace', inTeam: true }, ...more,
});

const store = getDefaultStore();
let held: CloudInviteListed[];
let requests: Array<[method: string, path: string]>;
/** What the website answers in place of its own answer, by method. */
let refusal: Record<string, () => Response>;
let commands: TestCommands;

const answer = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

beforeEach(async () => {
  await setLanguage('en');
  dismissAllNotifications();
  held = [];
  requests = [];
  refusal = {};
  vi.stubGlobal('fetch', vi.fn(async (url: RequestInfo | URL, init: RequestInit = {}) => {
    const path = String(url).replace(/^.*\/api\//, '/');
    const method = init.method ?? 'GET';
    requests.push([method, path]);
    if (refusal[method]) return refusal[method]();
    if (method === 'DELETE') {
      const id = new URLSearchParams(path.split('?')[1]).get('id');
      held = held.map(one => (one.id === id ? { ...one, revokedAt: new Date().toISOString() } : one));
      return answer(200, { success: true });
    }
    return answer(200, { success: true, data: { invites: held } });
  }));
  store.set(collabSessionAtom, IDLE_COLLAB_SESSION);
});
afterEach(() => {
  act(() => { for (const dialog of getDialogSnapshot()) resolveDialog(dialog.id, null); });
  commands.dispose();
  store.set(collabSessionAtom, IDLE_COLLAB_SESSION);
  vi.unstubAllGlobals();
});

/** Opens the dialog for the workflow, whose row this person's team has (`team`) or not. */
function open({ team = true, session = {} }: { team?: boolean; session?: Partial<CollabSessionState> } = {}) {
  const queue = { isServerBacked: (id: string) => team && id === WORKFLOW };
  commands = installTestCommands({ services: { cloudRows: () => ({ queue }) as never } });
  store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, ...session });
  return render(<ShareDialog workflowId={WORKFLOW} isOpen onClose={() => undefined} />);
}
const rows = () => screen.queryAllByRole('listitem');
const rowOf = async (text: string | RegExp) => (await screen.findByText(text)).closest('li')!;
const shown = (id: string, expiresAt?: string): Partial<CollabSessionState> => ({
  status: 'active', cloudLink: { workflowId: WORKFLOW, link: 'https://cloud.example/build?invite=bni_1', id, expiresAt },
});
async function cancelLink(row: HTMLElement, sure = true) {
  await userEvent.click(within(row).getByRole('button', { name: 'Cancel link' }));
  await waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
  const [question] = getDialogSnapshot();
  await act(async () => resolveDialog(question.id, sure));
  return question;
}
const toasts = () => getNotificationsSnapshot().map(toast => [toast.tone, toast.title]);

describe('the links of a workflow in the Share dialog', () => {
  it('says who made each one, what it gives, how often it was used and when it ends', async () => {
    held = [
      link('a', { useCount: 1 }),
      link('b', { role: 'viewer', useCount: 3, maxUses: 5, expiresAt: null, madeBy: { name: 'Mallory Maker', inTeam: false } }),
    ];
    open();
    const present = await rowOf('Made by Ada Lovelace');
    expect(present).toHaveTextContent('Used once');
    expect(present).toHaveTextContent(`Ends on ${dayOf(END)}`);
    expect(within(present).getByText('Editor')).toBeInTheDocument();
    expect(present).not.toHaveTextContent('No longer in the team');

    const gone = await rowOf('Made by Mallory Maker');
    expect(gone).toHaveTextContent('No longer in the team');
    expect(gone).toHaveTextContent('Used 3 of 5 times');
    expect(gone).toHaveTextContent('No end date');
    expect(within(gone).getByText('Viewer')).toBeInTheDocument();
    expect(requests).toEqual([['GET', `/collab/invites?workflowId=${WORKFLOW}`]]);
  });

  it('claims nothing about a maker who is not known, whose name is not, or of whom an older website says nothing', async () => {
    held = [link('deleted', { madeBy: null }), link('older', { madeBy: undefined }), link('nameless', { madeBy: { name: null, inTeam: false } })];
    open();
    await waitFor(() => expect(rows()).toHaveLength(3));
    const [deleted, older, nameless] = rows();
    for (const row of [deleted, older]) {
      expect(row).toHaveTextContent('Maker not known');
      expect(row).not.toHaveTextContent('in the team');
    }
    expect(nameless).toHaveTextContent('Made by somebody without a name');
    expect(nameless).toHaveTextContent('No longer in the team');
  });

  it('leaves out the links that ended, and says so when none is left', async () => {
    held = [link('cancelled', { revokedAt: inDays(-1) }), link('over', { expiresAt: inDays(-1) })];
    open();
    expect(await screen.findByText('No link of this workflow works now.')).toBeInTheDocument();
    expect(rows()).toHaveLength(0);
  });

  it('cancels a link after one question that says what happens to who is in', async () => {
    held = [link('a'), link('b', { madeBy: { name: 'Mallory Maker', inTeam: false } })];
    open();
    const question = await cancelLink(await rowOf('Made by Mallory Maker'));
    expect(question.message).toContain('Nobody new gets in');
    expect(question.message).toContain('within 15 minutes');
    await waitFor(() => expect(rows()).toHaveLength(1));
    expect(rows()[0]).toHaveTextContent('Ada Lovelace');
    expect(requests.at(-1)).toEqual(['DELETE', '/collab/invites?id=b']);
    expect(toasts()).toEqual([['success', 'Link cancelled']]);
  });

  it('cancels nothing when the person keeps the link', async () => {
    held = [link('a')];
    open();
    await cancelLink(await rowOf(/Ada/), false);
    expect(rows()).toHaveLength(1);
    expect(requests.map(([method]) => method)).toEqual(['GET']);
  });

  it('leaves a link in the list that could not be cancelled, and says that it still works', async () => {
    held = [link('a')];
    refusal.DELETE = () => answer(403, { success: false, error: 'Insufficient permissions' });
    open({ session: shown('a', END) });
    await cancelLink(await rowOf(/Ada/));
    await waitFor(() => expect(toasts()).toEqual([['error', 'Cancelling the link failed. If it is still in the list, it works: try again.']]));
    expect(rows()).toHaveLength(1);
    expect(within(rows()[0]).getByRole('button', { name: 'Cancel link' })).toBeEnabled();
    expect(screen.getByText(/invite=bni_1/)).toBeInTheDocument();
  });

  it('shows a link as gone when only the answer to its cancel was lost', async () => {
    held = [link('a')];
    refusal.DELETE = () => {
      held = [];
      return answer(502, null);
    };
    open();
    await cancelLink(await rowOf(/Ada/));
    expect(await screen.findByText('No link of this workflow works now.')).toBeInTheDocument();
    expect(requests.map(([method]) => method)).toEqual(['GET', 'DELETE', 'GET']);
  });

  it('takes the cancelled link out of the dialog when it is the one shown, and offers a new one', async () => {
    held = [link('a')];
    open({ session: shown('a', END) });
    expect(screen.getByText(/invite=bni_1/)).toBeInTheDocument();
    const row = await rowOf(/Ada/);
    expect(row).toHaveTextContent('The link above');
    await cancelLink(row);
    expect(await screen.findByRole('button', { name: 'Create link' })).toBeInTheDocument();
    expect(screen.queryByText(/invite=bni_1/)).toBeNull();
    expect(store.get(collabSessionAtom)).toMatchObject({ status: 'active', cloudLink: null });
    await waitFor(() => expect(rows()).toHaveLength(0));
  });

  it('keeps the link that is shown when another one is cancelled', async () => {
    held = [link('a'), link('b', { madeBy: null })];
    open({ session: shown('a', END) });
    await cancelLink(await rowOf('Maker not known'));
    await waitFor(() => expect(rows()).toHaveLength(1));
    expect(screen.getByText(/invite=bni_1/)).toBeInTheDocument();
  });

  it('lists a link that is made while the dialog is open', async () => {
    open();
    await screen.findByText('No link of this workflow works now.');
    held = [link('new')];
    act(() => store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, ...shown('new', END) }));
    expect(await rowOf(/Ada/)).toHaveTextContent('Not used yet');
  });

  it('says when the list could not be read, and reads it again', async () => {
    held = [link('a')];
    refusal.GET = () => answer(500, { success: false, error: 'Internal error' });
    open();
    expect(await screen.findByRole('alert')).toHaveTextContent('The links of this workflow could not be read.');
    refusal = {};
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await rowOf(/Ada/)).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows a guest who came by a link nothing of it, and asks the website nothing', async () => {
    held = [link('a')];
    open({ team: false, session: { status: 'active', joined: { workflowId: WORKFLOW, role: 'editor' } } });
    await act(() => new Promise(resolve => setTimeout(resolve, 20)));
    expect(screen.queryByText('Links that work now')).toBeNull();
    expect(requests).toEqual([]);
  });
});

describe('what the Share dialog of the hosted editor says about a link', () => {
  it('names the day it ends and that the team can cancel it, not the server that runs', () => {
    open({ session: shown('a', END) });
    expect(screen.getByText(`This link works until ${dayOf(END)}. Your team can cancel it before that.`)).toBeInTheDocument();
    expect(screen.queryByText(/server is running/)).toBeNull();
  });

  it('names no day when an older website gave none', () => {
    open({ session: shown('a') });
    expect(screen.getByText('Your team can cancel this link at any time.')).toBeInTheDocument();
  });

  it('says before there is one what a link lets people do, in the language on screen', async () => {
    await setLanguage('es');
    held = [link('a', { useCount: 2 })];
    open();
    expect(screen.getByText('Con un enlace, quien no tiene cuenta puede abrir y cambiar este flujo de trabajo.')).toBeInTheDocument();
    expect(screen.queryByText(/sala temporal|servidor/)).toBeNull();
    const row = await rowOf('Creado por Ada Lovelace');
    expect(row).toHaveTextContent('Usado 2 veces');
    expect(row).toHaveTextContent(`Termina el ${dayOf(END, 'es')}`);
  });
});
