import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { startKeybindingService } from '../commands/keybindingService';
import InspectorParams, { type ParamLink } from '../features/inspector/InspectorParams';
import { setLanguage } from '../i18n';
import type { NodeMetadata } from '../types';
import { installTestCommands, type TestCommands } from './helpers/commands';

// Enter commits an inspector field and keeps the caret there. Ctrl+Z then
// takes back the workflow's change, as it would on the canvas; while the
// field holds text of its own that is not committed yet, Ctrl+Z is the
// field's text undo.

const meta: NodeMetadata = {
  id: 'tool', display_name: 'Trim reads', category: 'trimming',
  input_types: { required: { adapter: { type: 'STRING', default: 'AGATC' } }, optional: { threads: { type: 'INT', default: 4 } } },
};
const NO_LINKS: ReadonlyMap<string, ParamLink> = new Map();

let commands: TestCommands;
let stopKeys: () => void;

function press(target: Element, init: KeyboardEventInit): KeyboardEvent {
  const event = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init });
  act(() => { target.dispatchEvent(event); });
  return event;
}
const undo = { key: 'z', code: 'KeyZ', ctrlKey: true };
const redo = { key: 'y', code: 'KeyY', ctrlKey: true };

beforeEach(async () => {
  await setLanguage('en');
  commands = installTestCommands();
  stopKeys = startKeybindingService();
});

afterEach(() => {
  stopKeys();
  commands.dispose();
});

describe('Ctrl+Z in an inspector field', () => {
  it('undoes the workflow once the field holds nothing of its own, and is the field\'s own while it does', () => {
    const onParam = vi.fn();
    const element = (params: Record<string, unknown>) => (
      <InspectorParams meta={meta} params={params} links={NO_LINKS} kept={[]} onParam={onParam} onShowOnNode={vi.fn()} />
    );
    const view = render(element({ adapter: 'AGATC' }));
    const field = screen.getByLabelText('Adapter');
    act(() => field.focus());

    // Nothing typed yet: the workflow's last change.
    expect(press(field, undo).defaultPrevented).toBe(true);
    expect(commands.services.undo).toHaveBeenCalledOnce();

    // Typed, not committed: the text's own undo.
    fireEvent.change(field, { target: { value: 'AGATCGG' } });
    expect(press(field, undo).defaultPrevented).toBe(false);
    expect(press(field, redo).defaultPrevented).toBe(false);
    expect(commands.services.undo).toHaveBeenCalledOnce();
    expect(commands.services.redo).not.toHaveBeenCalled();

    // Enter commits and keeps the caret; the workflow then holds the value.
    press(field, { key: 'Enter', code: 'Enter' });
    expect(onParam).toHaveBeenCalledExactlyOnceWith('adapter', 'AGATCGG');
    view.rerender(element({ adapter: 'AGATCGG' }));
    expect(field).toHaveFocus();
    expect(press(field, undo).defaultPrevented).toBe(true);
    expect(commands.services.undo).toHaveBeenCalledTimes(2);
    expect(press(field, redo).defaultPrevented).toBe(true);
    expect(commands.services.redo).toHaveBeenCalledOnce();
  });

  it('leaves the search box its own text undo', () => {
    render(<InspectorParams meta={meta} params={{}} links={NO_LINKS} kept={[]} onParam={vi.fn()} onShowOnNode={vi.fn()} />);
    const search = screen.getByRole('searchbox', { name: 'Search parameters by name or description' });
    expect(press(search, undo).defaultPrevented).toBe(false);
    expect(commands.services.undo).not.toHaveBeenCalled();
  });
});
