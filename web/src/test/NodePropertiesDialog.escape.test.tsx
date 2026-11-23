import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import NodePropertiesDialog from '../components/canvas/NodePropertiesDialog';
import { setLanguage } from '../i18n';
import type { NodeMetadata, WorkflowNode } from '../types';

const meta: NodeMetadata = {
  id: 'trim', display_name: 'Trim reads', category: 'QC',
  input_types: { required: {
    adapter: { type: 'STRING', default: 'AGATCGGAAGAGC' },
    quality: { type: 'INT', default: 20 },
    extra: { type: 'JSON', default: {} },
  } },
};
const node: WorkflowNode = {
  id: 'n1', type: 'trim', position: [0, 0], params: { adapter: 'CTGTCTCTTATA', quality: 20, extra: {} }, ui: { title: 'Trim' },
};

function open() {
  const handlers = { onRename: vi.fn(), onParamChange: vi.fn(), onClose: vi.fn() };
  render(<NodePropertiesDialog node={node} objectInfo={{ trim: meta }} {...handlers} />);
  return handlers;
}

/** Type into a field the way a person does: it has focus while they type. */
function type(field: HTMLElement, value: string) {
  act(() => field.focus());
  fireEvent.change(field, { target: { value } });
}

function escape(field: Element) {
  fireEvent.keyDown(field, { key: 'Escape' });
}

afterEach(cleanup);

describe('Escape in the node properties dialog', () => {
  it('reverts a text field with an edit and keeps the dialog open; a second Escape closes it', async () => {
    await setLanguage('en');
    const { onParamChange, onClose } = open();
    const adapter = screen.getByLabelText('Adapter');
    type(adapter, 'NNNN');

    escape(adapter);
    expect(adapter).toHaveValue('CTGTCTCTTATA');
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog')).toBeInTheDocument();

    escape(adapter);
    expect(onClose).toHaveBeenCalledOnce();
    expect(onParamChange).not.toHaveBeenCalled();
  });

  it('reverts a number field with an edit', async () => {
    await setLanguage('en');
    const { onParamChange, onClose } = open();
    const quality = screen.getByLabelText('Quality');
    type(quality, '35');

    escape(quality);
    expect(quality).toHaveValue('20');
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.blur(quality);
    expect(onParamChange).not.toHaveBeenCalled();
  });

  it('reverts the name field with an edit', async () => {
    await setLanguage('en');
    const { onRename, onClose } = open();
    const name = screen.getByLabelText('Name');
    type(name, 'Trim adapters');

    escape(name);
    expect(name).toHaveValue('Trim');
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.blur(name);
    expect(onRename).not.toHaveBeenCalled();
  });

  it('closes at once when the focused field holds no edit', async () => {
    await setLanguage('en');
    const { onParamChange, onRename, onClose } = open();
    const adapter = screen.getByLabelText('Adapter');
    act(() => adapter.focus());

    escape(adapter);
    expect(onClose).toHaveBeenCalledOnce();
    expect(onParamChange).not.toHaveBeenCalled();
    expect(onRename).not.toHaveBeenCalled();
  });
});

describe('closing the node properties dialog', () => {
  it('applies the edit of the focused field before Done closes it', async () => {
    await setLanguage('en');
    const { onParamChange, onClose } = open();
    type(screen.getByLabelText('Quality'), '35');

    // A click without a press first, as from the keyboard: the field still has focus.
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(onParamChange).toHaveBeenCalledExactlyOnceWith('n1', 'quality', 35);
    expect(onClose).toHaveBeenCalledOnce();
    expect(onParamChange.mock.invocationCallOrder[0]).toBeLessThan(onClose.mock.invocationCallOrder[0]);
  });

  it('applies a new name before the close button closes it', async () => {
    await setLanguage('en');
    const { onRename, onClose } = open();
    type(screen.getByLabelText('Name'), 'Trim adapters');

    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(onRename).toHaveBeenCalledExactlyOnceWith('n1', 'Trim adapters');
    expect(onClose).toHaveBeenCalledOnce();
  });

  it('stays open on JSON that does not parse rather than dropping it', async () => {
    await setLanguage('en');
    const { onParamChange, onClose } = open();
    const extra = screen.getByLabelText('Extra');
    type(extra, '{"min_length": ');

    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(onClose).not.toHaveBeenCalled();
    expect(onParamChange).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(extra);
    expect(extra).toHaveValue('{"min_length": ');

    // Escape gives up the broken edit; the dialog then closes as usual.
    escape(extra);
    expect(extra).toBeValid();
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(onClose).toHaveBeenCalledOnce();
    expect(onParamChange).not.toHaveBeenCalled();
  });
});
