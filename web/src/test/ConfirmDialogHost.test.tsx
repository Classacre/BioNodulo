import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { ConfirmDialogHost } from '../components/ui/ConfirmDialogHost';
import { Dialog } from '../components/ui/Dialog';
import { alertDialog, choiceDialog, confirmDialog, getDialogSnapshot, promptDialog, resolveDialog } from '../state/dialogs';
import '../i18n';

// jsdom has no layout, so every element reports a null offsetParent and the
// focus trap would see nothing it can focus. Report the parent instead.
const offsetParent = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetParent');
beforeAll(() => {
  Object.defineProperty(HTMLElement.prototype, 'offsetParent', {
    configurable: true,
    get(this: HTMLElement) { return this.parentElement; },
  });
});
afterAll(() => {
  if (offsetParent) Object.defineProperty(HTMLElement.prototype, 'offsetParent', offsetParent);
});
afterEach(() => {
  act(() => { for (const request of getDialogSnapshot()) resolveDialog(request.id, null); });
  cleanup();
});

const flushTimers = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });

/** A page with a button that asks for confirmation, as panels do. */
function Asker({ ask }: { ask: () => Promise<unknown> }) {
  const [answer, setAnswer] = useState<string>('none');
  return (
    <>
      <button type="button" onClick={() => { void ask().then(value => setAnswer(String(value))); }}>Ask</button>
      <output aria-label="Answer">{answer}</output>
      <ConfirmDialogHost />
    </>
  );
}

async function ask() {
  const opener = screen.getByRole('button', { name: 'Ask' });
  opener.focus();
  fireEvent.click(opener);
  await flushTimers();
  return opener;
}

describe('ConfirmDialogHost', () => {
  it('shows a confirmation through the shared dialog, starting on Cancel', async () => {
    render(<Asker ask={() => confirmDialog({ title: 'Delete environment?', message: 'This removes rna env.', tone: 'danger', confirmLabel: 'Delete' })} />);
    await ask();

    const dialog = screen.getByRole('dialog', { name: 'Delete environment?' });
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    expect(dialog).toHaveClass('modal-content', 'confirm-dialog');
    expect(dialog).toHaveAccessibleDescription('This removes rna env.');
    expect(screen.getByRole('button', { name: 'Cancel' })).toHaveFocus();
    expect(screen.getByRole('button', { name: 'Delete' })).toHaveClass('bn-ui-button-danger');
  });

  it('answers No on Escape and gives focus back to what asked', async () => {
    render(<Asker ask={() => confirmDialog('Discard the draft?')} />);
    const opener = await ask();

    fireEvent.keyDown(document.activeElement as HTMLElement, { key: 'Escape' });
    await flushTimers();

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByLabelText('Answer')).toHaveTextContent('false');
    expect(opener).toHaveFocus();
  });

  it('closes a question by itself once there is nothing left to ask, and no other one', async () => {
    const choices = [{ value: 'mine', label: 'Keep mine' }, { value: 'theirs', label: 'Use theirs' }] as const;
    const moot = new AbortController();
    render(<Asker ask={() => choiceDialog({ title: 'Which version?', message: 'They differ.', choices }, moot.signal)} />);
    const opener = await ask();
    const another = confirmDialog('Discard the draft?');
    expect(screen.getByRole('dialog', { name: 'Which version?' })).toBeInTheDocument();

    act(() => moot.abort());
    await flushTimers();
    expect(screen.queryByRole('dialog', { name: 'Which version?' })).not.toBeInTheDocument();
    expect(screen.getByLabelText('Answer')).toHaveTextContent('null');
    expect(getDialogSnapshot().map(dialog => dialog.message)).toEqual(['Discard the draft?']);
    act(() => resolveDialog(getDialogSnapshot()[0].id, false));
    await expect(another).resolves.toBe(false);
    await flushTimers();
    expect(opener).toHaveFocus();
  });

  it('keeps the answer a question was given before there was nothing left to ask', async () => {
    const moot = new AbortController();
    const answer = choiceDialog({ title: 'Which version?', message: 'They differ.', choices: [{ value: 'mine', label: 'Keep mine' }] }, moot.signal);
    act(() => resolveDialog(getDialogSnapshot()[0].id, 'mine'));
    moot.abort();
    await expect(answer).resolves.toBe('mine');
  });

  it('keeps Tab inside the confirmation', async () => {
    render(<Asker ask={() => confirmDialog('Discard the draft?')} />);
    await ask();
    const cancel = screen.getByRole('button', { name: 'Cancel' });
    const confirm = screen.getByRole('button', { name: 'Confirm' });

    fireEvent.keyDown(cancel, { key: 'Tab' });
    confirm.focus();
    fireEvent.keyDown(confirm, { key: 'Tab' });
    expect(cancel).toHaveFocus();
    fireEvent.keyDown(cancel, { key: 'Tab', shiftKey: true });
    expect(confirm).toHaveFocus();
  });

  it('answers only the confirmation on Escape when it opened above another dialog', async () => {
    function Page() {
      const [open, setOpen] = useState(true);
      const [answer, setAnswer] = useState('none');
      return (
        <>
          {open && (
            <Dialog title="Workspace" onClose={() => setOpen(false)}>
              <button type="button" onClick={() => { void confirmDialog('Remove the file?').then(value => setAnswer(String(value))); }}>Remove</button>
            </Dialog>
          )}
          <output aria-label="Answer">{answer}</output>
          <ConfirmDialogHost />
        </>
      );
    }
    render(<Page />);
    await flushTimers();
    const remove = screen.getByRole('button', { name: 'Remove' });
    remove.focus();
    fireEvent.click(remove);
    await flushTimers();
    const confirmation = screen.getByRole('dialog', { name: /confirm/i });
    const workspace = screen.getByRole('dialog', { name: 'Workspace' });
    const depth = (dialog: HTMLElement) => Number(/\+ (\d+)\)$/.exec((dialog.parentElement as HTMLElement).style.zIndex)?.[1]);
    expect(depth(confirmation)).toBeGreaterThan(depth(workspace));

    // Escape aimed at the dialog below still belongs to the confirmation.
    fireEvent.keyDown(remove, { key: 'Escape' });
    await flushTimers();

    expect(screen.getByLabelText('Answer')).toHaveTextContent('false');
    expect(screen.queryByRole('dialog', { name: /confirm/i })).not.toBeInTheDocument();
    expect(screen.getByRole('dialog', { name: 'Workspace' })).toBeInTheDocument();
    expect(remove).toHaveFocus();
  });

  it('starts a prompt in its field with the default value and submits it on Enter', async () => {
    const user = userEvent.setup();
    render(<Asker ask={() => promptDialog({ message: 'Name the snippet', defaultValue: 'align' })} />);
    await ask();
    const field = screen.getByRole('textbox');
    expect(field).toHaveFocus();
    expect(field).toHaveValue('align');

    await user.clear(field);
    await user.type(field, 'trim reads{Enter}');
    await flushTimers();

    expect(screen.getByLabelText('Answer')).toHaveTextContent('trim reads');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('cancels a prompt from the backdrop with no value', async () => {
    render(<Asker ask={() => promptDialog('Name the snippet')} />);
    await ask();
    const dialog = screen.getByRole('dialog', { name: 'Enter details' });

    fireEvent.click(dialog.parentElement as HTMLElement);
    await flushTimers();

    expect(screen.getByLabelText('Answer')).toHaveTextContent('null');
  });

  it('starts an alert on OK and shows queued requests one at a time, in order', async () => {
    const user = userEvent.setup();
    const answers: string[] = [];
    render(
      <Asker ask={() => {
        void alertDialog({ title: 'Share link', message: 'https://example.test/w/1' }).then(() => answers.push('alert'));
        return confirmDialog('Then this?').then(value => { answers.push(`confirm:${value}`); return value; });
      }} />,
    );
    await ask();

    const alert = screen.getByRole('dialog', { name: 'Share link' });
    expect(screen.getByRole('button', { name: 'OK' })).toHaveFocus();
    expect(screen.queryByText('Then this?')).not.toBeInTheDocument();

    await user.keyboard('{Enter}');
    await flushTimers();
    expect(alert).not.toBeInTheDocument();
    expect(screen.getByText('Then this?')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Cancel' })).toHaveFocus();

    await user.click(screen.getByRole('button', { name: 'Confirm' }));
    await flushTimers();
    expect(answers).toEqual(['alert', 'confirm:true']);
  });

  it('shows a choice with its buttons in order, starting on the primary one, and resolves to the chosen value or null', async () => {
    render(<Asker ask={() => choiceDialog({
      title: 'Close “QC”?',
      message: 'This workflow could not be saved on this computer.',
      choices: [
        { value: 'discard', label: 'Close anyway' },
        { value: 'cancel', label: 'Cancel' },
        { value: 'save', label: 'Save a copy', primary: true },
      ],
    })} />);
    await ask();
    const dialog = screen.getByRole('dialog', { name: 'Close “QC”?' });
    expect(dialog).toHaveAccessibleDescription('This workflow could not be saved on this computer.');
    expect(within(dialog).getAllByRole('button').map(button => button.textContent)).toEqual(['Close anyway', 'Cancel', 'Save a copy']);
    expect(screen.getByRole('button', { name: 'Save a copy' })).toHaveFocus();
    expect(screen.getByRole('button', { name: 'Save a copy' })).toHaveClass('bn-ui-button-primary');
    fireEvent.click(screen.getByRole('button', { name: 'Close anyway' }));
    await flushTimers();
    expect(screen.getByRole('status', { name: 'Answer' })).toHaveTextContent('discard');

    await ask();
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
    await flushTimers();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByRole('status', { name: 'Answer' })).toHaveTextContent('null');
  });
});
