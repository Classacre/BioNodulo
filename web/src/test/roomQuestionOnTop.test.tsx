// A question about a room often comes right after a link was made, whose
// dialog opens by itself. While the question is open that dialog is out of
// the way, however late it or its code comes, and afterwards it is back.

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RoomQuestion } from '../collab/firstSync';
import { RoomSync } from '../collab/roomSync';
import { askRoomQuestion } from '../collab/roomQuestions';
import { ConfirmDialogHost } from '../components/ui/ConfirmDialogHost';
import { ModalHost } from '../features/modals/ModalHost';
import { activeModalAtom, closeModal, openModal } from '../features/modals/modalRegistry';
import { getDialogSnapshot, resolveDialog } from '../state/dialogs';
import { openWorkflowAtom } from '../state/openTab';
import { arrived, node, roomHost, roomOf, workflow } from './helpers/roomHost';
import '../i18n';

vi.mock('../api/client', () => ({
  ApiError: class extends Error {},
  apiPost: vi.fn(async () => ({})), apiGet: vi.fn(async () => ({ shares: [] })), apiDelete: vi.fn(async () => ({})),
}));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));

const store = getDefaultStore();
const QUESTION = 'Two versions of this workflow';
const SHARE = 'Share workflow';
const session: RoomQuestion = { kind: 'session', workflowName: 'W' };

const opened = () => screen.queryAllByRole('dialog').map(dialog => dialog.getAttribute('aria-label'));
const active = () => store.get(activeModalAtom)?.id ?? null;
const settle = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 50)); });

/** Asks, and keeps the answer. */
function ask(moot?: AbortSignal) {
  const result: { answer?: unknown } = {};
  void askRoomQuestion(session, moot).then(answer => { result.answer = answer; });
  return result;
}

beforeEach(() => {
  store.set(openWorkflowAtom, workflow('wf', 'W', [node('a')]));
  store.set(activeModalAtom, null);
  render(<><ModalHost /><ConfirmDialogHost /></>);
});
afterEach(() => {
  act(() => {
    for (const dialog of getDialogSnapshot()) resolveDialog(dialog.id, null);
    store.set(activeModalAtom, null);
    store.set(openWorkflowAtom, null);
  });
});

describe('a question about a room', () => {
  // The first case of this file: later ones find the dialog's code loaded.
  it('is alone on screen while the code of the Share dialog is on its way, and one Escape answers it', async () => {
    let result!: ReturnType<typeof ask>;
    act(() => {
      openModal('share');
      result = ask();
    });
    expect(opened()).toEqual([QUESTION]);
    // Longer than the loading dialog waits before it shows itself.
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 500)); });
    expect(opened()).toEqual([QUESTION]);
    expect(screen.getByRole('button', { name: "Use the session's version" })).toHaveFocus();

    fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
    await waitFor(() => expect(result.answer).toBeNull());
    const share = await waitFor(() => screen.getByRole('dialog', { name: SHARE }), { timeout: 5000 });
    expect(opened()).toEqual([SHARE]);
    await waitFor(() => expect(share).toContainElement(document.activeElement as HTMLElement));
  }, 15000);

  it('takes the place of a Share dialog that is drawn already, which is back after an answer by button', async () => {
    act(() => openModal('share'));
    await waitFor(() => expect(opened()).toEqual([SHARE]));
    let result!: ReturnType<typeof ask>;
    act(() => { result = ask(); });
    expect(opened()).toEqual([QUESTION]);
    await settle();
    expect(screen.getByRole('button', { name: "Use the session's version" })).toHaveFocus();

    fireEvent.click(screen.getByRole('button', { name: 'Keep mine' }));
    await waitFor(() => expect(opened()).toEqual([SHARE]));
    expect(result.answer).toBe('mine');
    // Closed by the person, it stays closed.
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
    await waitFor(() => expect(opened()).toEqual([]));
  });

  it.each(['share', 'invite'] as const)('keeps back the %s dialog of a link that is finished while it is open', async id => {
    act(() => { ask(); });
    act(() => openModal(id));
    await settle();
    expect(opened()).toEqual([QUESTION]);
    expect(active()).toBeNull();
    await act(async () => { resolveDialog(getDialogSnapshot()[0].id, 'theirs'); });
    expect(active()).toBe(id);
  });

  it('brings back the first of the two when both came', async () => {
    act(() => { openModal('share'); ask(); });
    act(() => openModal('invite'));
    await act(async () => { resolveDialog(getDialogSnapshot()[0].id, null); });
    expect(active()).toBe('share');
  });

  it('does not put the Share dialog over another one that is open by the time of the answer', async () => {
    act(() => { openModal('share'); ask(); });
    act(() => openModal('shortcuts'));
    await act(async () => { resolveDialog(getDialogSnapshot()[0].id, null); });
    expect(active()).toBe('shortcuts');
  });

  it('leaves every other dialog alone, and opens nothing where nothing was open', async () => {
    act(() => { openModal('import'); ask(); });
    expect(active()).toBe('import');
    await act(async () => { resolveDialog(getDialogSnapshot()[0].id, null); });
    expect(active()).toBe('import');

    act(() => closeModal('import'));
    act(() => { ask(); });
    await act(async () => { resolveDialog(getDialogSnapshot()[0].id, null); });
    expect(active()).toBeNull();
    // Nothing is watched any more.
    act(() => openModal('share'));
    expect(active()).toBe('share');
  });

  it('keeps the dialog aside until the last of two questions is answered', async () => {
    act(() => { openModal('share'); ask(); ask(); });
    await act(async () => { resolveDialog(getDialogSnapshot()[0].id, null); });
    expect(active()).toBeNull();
    await act(async () => { resolveDialog(getDialogSnapshot()[0].id, null); });
    expect(active()).toBe('share');
  });

  it('that settles itself, because the content it was about has come, brings the Share dialog back too', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      // The host has made a link; somebody is in the still empty room and fills it while the host is asked.
      const tab = { current: workflow('wf', 'W', [node('a')]) };
      const room = arrived(roomOf(workflow('wf', 'W', [])));
      const sync = new RoomSync(room, 'wf', roomHost(tab, { countOthers: () => 1, ask: askRoomQuestion }));
      act(() => openModal('share'));
      sync.start(true);
      await act(async () => { await vi.advanceTimersByTimeAsync(3500); });
      expect(getDialogSnapshot().map(dialog => dialog.title)).toEqual([QUESTION]);
      expect(active()).toBeNull();

      const content = roomOf(tab.current);
      await act(async () => {
        const { applyUpdate, encodeStateAsUpdate } = await import('yjs');
        applyUpdate(room, encodeStateAsUpdate(content), 'remote');
        await vi.advanceTimersByTimeAsync(500);
      });
      expect(sync.bound).toBe(true);
      expect(getDialogSnapshot()).toEqual([]);
      expect(active()).toBe('share');
      sync.stop();
    } finally {
      vi.useRealTimers();
    }
  });
});
