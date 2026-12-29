import { act, render, screen } from '@testing-library/react';
import { Provider } from 'jotai';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { CommandButton } from '../commands/CommandButton';
import { setCommandContext } from '../commands/context';
import { startKeybindingService } from '../commands/keybindingService';
import { registerCommands, type Command } from '../commands/registry';
import type { WorkflowCanvasRef } from '../components/canvas/WorkflowCanvas';
import LeftRail from '../components/layout/LeftRail';
import { CommandPaletteHost } from '../components/ui/CommandPalette';
import { loadNodeSearches } from '../features/nodeSearch/searchesOnFirstUse';
import { COMMAND_GROUPS, closeCommandPalette, isCommandPaletteOpen, openCommandPalette } from '../state/commandPalette';
import { setKeybinding } from '../state/keybindings';
import { installTestCommands, type TestCommands, type TestContext } from './helpers/commands';

const MAC_USER_AGENT = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15';

const KEYS = {
  run: { key: 'Enter', code: 'Enter', ctrlKey: true },
  group: { key: 'g', code: 'KeyG', ctrlKey: true },
  environment: { key: '4', code: 'Digit4', ctrlKey: true },
} satisfies Record<string, KeyboardEventInit>;

/** Press a key on `target` and return the event, so a test can see whether the key was claimed. */
function press(init: KeyboardEventInit, target: EventTarget = document.body): KeyboardEvent {
  const event = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init });
  act(() => { target.dispatchEvent(event); });
  return event;
}

function canvasStub() {
  return {
    createGroupFromSelection: vi.fn(),
    ungroupSelection: vi.fn(),
    exitSubgraph: vi.fn(),
    getSelectedNodeIds: () => ['a', 'frame'],
    getSelectedLinkIds: () => [] as string[],
    getSelectedFrameIds: () => ['frame'],
  };
}

function command(id: string, extra: Partial<Command> = {}): Command {
  return { id, titleKey: 'common.close', group: COMMAND_GROUPS.Tools, run: vi.fn(), ...extra };
}

// The palette's body loads on first use.
beforeAll(() => loadNodeSearches());

describe('the keybinding service', () => {
  let commands: TestCommands | undefined;
  const disposers: Array<() => void> = [];

  function install(context: TestContext = {}): TestCommands {
    commands = installTestCommands(context);
    return commands;
  }

  function register(...next: Command[]) {
    disposers.push(registerCommands(next));
  }

  function openOverlay(): HTMLElement {
    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay';
    document.body.appendChild(overlay);
    disposers.push(() => overlay.remove());
    return overlay;
  }

  beforeEach(() => {
    Element.prototype.scrollIntoView = vi.fn();
  });

  afterEach(() => {
    closeCommandPalette();
    disposers.splice(0).forEach(dispose => dispose());
    commands?.dispose();
    commands = undefined;
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  describe('the listener', () => {
    const keydown = (spy: { mock: { calls: unknown[][] } }) => spy.mock.calls.filter(([type]) => type === 'keydown');

    it('is one keydown listener on the window however many callers start it', () => {
      const add = vi.spyOn(window, 'addEventListener');
      const remove = vi.spyOn(window, 'removeEventListener');

      const stopFirst = startKeybindingService();
      const stopSecond = startKeybindingService();
      expect(keydown(add)).toHaveLength(1);

      // Stopping one caller, even twice, leaves the listener for the other.
      stopFirst();
      stopFirst();
      expect(keydown(remove)).toHaveLength(0);

      stopSecond();
      expect(keydown(remove)).toEqual([keydown(add)[0]]);
    });

    it('stays the only one when the commands and the controls that use them are mounted', () => {
      const add = vi.spyOn(window, 'addEventListener');
      const documentAdd = vi.spyOn(document, 'addEventListener');

      install();
      render(
        <Provider>
          <LeftRail active={null} />
          <CommandButton commandId="workflow.run" />
          <CommandPaletteHost />
        </Provider>,
      );
      act(() => openCommandPalette());

      // The key bindings stay one listener on the window. The open palette is
      // a modal dialog, so the dialog stack, which every open modal shares,
      // listens too while it is open: in the capture phase on the window and
      // once on the document. No control adds a listener of its own.
      const windowKeydown = keydown(add);
      expect(windowKeydown.filter(([, , options]) => options !== true)).toHaveLength(1);
      expect(windowKeydown.filter(([, , options]) => options === true)).toHaveLength(1);
      expect(keydown(documentAdd)).toHaveLength(1);
    });

    it('stops dispatching once the commands are uninstalled', () => {
      const { services } = install();
      commands!.dispose();
      commands = undefined;
      const again = installTestCommands();
      again.dispose();

      expect(press(KEYS.run).defaultPrevented).toBe(false);
      expect(services.runWorkflow).not.toHaveBeenCalled();
      expect(again.services.runWorkflow).not.toHaveBeenCalled();
    });
  });

  it('runs the command bound to the key and claims the key', () => {
    const { services } = install();

    expect(press(KEYS.run).defaultPrevented).toBe(true);
    expect(services.runWorkflow).toHaveBeenCalledOnce();

    // A key nothing is bound to stays with the browser.
    expect(press({ key: 'q', code: 'KeyQ', ctrlKey: true }).defaultPrevented).toBe(false);
    // So does the same key with other modifiers.
    expect(press({ key: 'Enter', code: 'Enter' }).defaultPrevented).toBe(false);
    expect(press({ key: 'Enter', code: 'Enter', ctrlKey: true, shiftKey: true }).defaultPrevented).toBe(false);
    expect(services.runWorkflow).toHaveBeenCalledOnce();
  });

  it('matches a shifted symbol by the key that was pressed', () => {
    const { services } = install();

    press({ key: '?', code: 'Slash', ctrlKey: true, shiftKey: true });

    expect(services.openDialog).toHaveBeenCalledExactlyOnceWith('shortcuts');
  });

  it('toggles the console, not the runs drawer, on both console keys', () => {
    const { services } = install();

    press({ key: '`', code: 'Backquote', ctrlKey: true });
    press({ key: '7', code: 'Digit7', ctrlKey: true });

    expect(services.toggleConsole).toHaveBeenCalledTimes(2);
    expect(services.toggleRunsDrawer).not.toHaveBeenCalled();
    expect(services.togglePanel).not.toHaveBeenCalled();
  });

  it('moves both the trigger and the label in the palette when a command is rebound', () => {
    const { services } = install();
    render(<CommandPaletteHost />);

    act(() => setKeybinding('workflow.run', 'Alt+Shift+R'));

    expect(press(KEYS.run).defaultPrevented).toBe(false);
    expect(services.runWorkflow).not.toHaveBeenCalled();
    expect(press({ key: 'R', code: 'KeyR', altKey: true, shiftKey: true }).defaultPrevented).toBe(true);
    expect(services.runWorkflow).toHaveBeenCalledOnce();

    act(() => openCommandPalette());
    const row = screen.getAllByRole('option').find(option => option.querySelector('.bn-ui-command-label')?.textContent === 'Run workflow');
    expect(row?.querySelector('.bn-ui-kbd-list')).toHaveAccessibleName('Alt+Shift+R');
  });

  it('groups the selection on its key, also after the key is changed', () => {
    const canvas = canvasStub();
    install({ canvas: canvas as unknown as WorkflowCanvasRef, hasSelection: true });

    expect(press(KEYS.group).defaultPrevented).toBe(true);
    expect(canvas.createGroupFromSelection).toHaveBeenCalledOnce();
    press({ key: 'G', code: 'KeyG', ctrlKey: true, shiftKey: true });
    expect(canvas.ungroupSelection).toHaveBeenCalledOnce();

    act(() => setKeybinding('canvas.group', 'Alt+G'));

    expect(press(KEYS.group).defaultPrevented).toBe(false);
    expect(canvas.createGroupFromSelection).toHaveBeenCalledOnce();
    press({ key: 'g', code: 'KeyG', altKey: true });
    expect(canvas.createGroupFromSelection).toHaveBeenCalledTimes(2);
  });

  it('runs a command that ignores auto-repeat once per key press, and still claims the repeats', () => {
    const canvas = canvasStub();
    const { services } = install({ canvas: canvas as unknown as WorkflowCanvasRef, hasSelection: true });

    press(KEYS.group);
    expect(press({ ...KEYS.group, repeat: true }).defaultPrevented).toBe(true);
    expect(canvas.createGroupFromSelection).toHaveBeenCalledOnce();

    // Undo repeats while the key is held.
    press({ key: 'z', code: 'KeyZ', ctrlKey: true });
    press({ key: 'z', code: 'KeyZ', ctrlKey: true, repeat: true });
    expect(services.undo).toHaveBeenCalledTimes(2);
  });

  it('leaves a copy key to the browser and runs its command from the copy event the key fires', () => {
    install();
    const run = vi.fn();
    register(command('test.copy', { defaultBinding: 'Mod+J', clipboardEvent: 'copy', run }));
    const key = { key: 'j', code: 'KeyJ', ctrlKey: true };

    expect(press(key).defaultPrevented).toBe(false);
    const copy = new Event('copy', { bubbles: true, cancelable: true });
    act(() => { document.body.dispatchEvent(copy); });
    expect(run).toHaveBeenCalledOnce();
    expect(run.mock.calls[0][1]).toEqual({ clipboardEvent: copy });

    // A copy event that no key asked for is not the command's.
    act(() => { document.body.dispatchEvent(new Event('copy', { bubbles: true })); });
    expect(run).toHaveBeenCalledOnce();
  });

  it('runs a clipboard command without the event when the browser fires none, and once per press', () => {
    vi.useFakeTimers();
    try {
      install();
      const run = vi.fn();
      register(command('test.paste', { defaultBinding: 'Mod+J', clipboardEvent: 'paste', allowRepeat: false, run }));
      const key = { key: 'j', code: 'KeyJ', ctrlKey: true };

      press(key);
      press({ ...key, repeat: true });
      act(() => { vi.runAllTimers(); });
      expect(run).toHaveBeenCalledOnce();
      expect(run.mock.calls[0][1]).toBeUndefined();
      // The event the browser fires late, after the command ran, does not run it again.
      act(() => { document.body.dispatchEvent(new Event('paste', { bubbles: true })); });
      expect(run).toHaveBeenCalledOnce();
    } finally {
      vi.useRealTimers();
    }
  });

  it('leaves a level of a subgraph on Escape', () => {
    const canvas = canvasStub();
    install({ canvas: canvas as unknown as WorkflowCanvasRef, hasSelection: true });

    press({ key: 'Escape', code: 'Escape' });
    expect(canvas.exitSubgraph).toHaveBeenCalledOnce();

    // Escape under a dialog belongs to the dialog.
    openOverlay();
    expect(press({ key: 'Escape', code: 'Escape' }).defaultPrevented).toBe(false);
    expect(canvas.exitSubgraph).toHaveBeenCalledOnce();
  });

  it('maps Mod to Cmd on a Mac', () => {
    vi.stubGlobal('navigator', { userAgent: MAC_USER_AGENT });
    const canvas = canvasStub();
    const { services } = install({ canvas: canvas as unknown as WorkflowCanvasRef, hasSelection: true });

    expect(press({ key: 'g', code: 'KeyG', ctrlKey: true }).defaultPrevented).toBe(false);
    expect(canvas.createGroupFromSelection).not.toHaveBeenCalled();

    expect(press({ key: 'g', code: 'KeyG', metaKey: true }).defaultPrevented).toBe(true);
    expect(canvas.createGroupFromSelection).toHaveBeenCalledOnce();

    press({ key: 'Enter', code: 'Enter', metaKey: true });
    expect(services.runWorkflow).toHaveBeenCalledOnce();
  });

  it('leaves the key to a text field that has focus, unless the command asks for it', () => {
    const { services } = install();
    const always = command('test.always', { defaultBinding: 'Mod+J', allowInInputs: true });
    register(always);
    render(
      <>
        <input aria-label="field" />
        <div aria-label="rich" contentEditable suppressContentEditableWarning><span>text</span></div>
      </>,
    );
    const field = screen.getByLabelText('field');

    expect(press(KEYS.run, field).defaultPrevented).toBe(false);
    expect(press(KEYS.run, screen.getByText('text')).defaultPrevented).toBe(false);
    expect(services.runWorkflow).not.toHaveBeenCalled();

    expect(press({ key: 'j', code: 'KeyJ', ctrlKey: true }, field).defaultPrevented).toBe(true);
    expect(always.run).toHaveBeenCalledOnce();
  });

  it('gives a command the keys of the fields it accepts, and leaves the others to their field', () => {
    install();
    const own = command('test.own', { defaultBinding: 'Mod+J', allowInInputs: field => field.dataset.own === 'yes' });
    register(own);
    render(<><input aria-label="own" data-own="yes" /><input aria-label="other" /></>);

    expect(press({ key: 'j', code: 'KeyJ', ctrlKey: true }, screen.getByLabelText('other')).defaultPrevented).toBe(false);
    expect(own.run).not.toHaveBeenCalled();
    expect(press({ key: 'j', code: 'KeyJ', ctrlKey: true }, screen.getByLabelText('own')).defaultPrevented).toBe(true);
    expect(own.run).toHaveBeenCalledOnce();
    // Outside every field the binding works as always.
    press({ key: 'j', code: 'KeyJ', ctrlKey: true });
    expect(own.run).toHaveBeenCalledTimes(2);
  });

  it('keeps editor shortcuts off the editor underneath an open overlay, and runs modal ones only there', () => {
    const { services } = install();
    const modal = command('test.modal', { defaultBinding: 'Alt+M', scope: 'modal' });
    register(modal);
    const key = { key: 'm', code: 'KeyM', altKey: true };

    expect(press(key).defaultPrevented).toBe(false);
    expect(modal.run).not.toHaveBeenCalled();

    const overlay = openOverlay();
    expect(press(KEYS.run).defaultPrevented).toBe(false);
    expect(services.runWorkflow).not.toHaveBeenCalled();
    expect(press(key).defaultPrevented).toBe(true);
    expect(modal.run).toHaveBeenCalledOnce();

    overlay.remove();
    press(KEYS.run);
    expect(services.runWorkflow).toHaveBeenCalledOnce();
  });

  it('counts the open command palette as an overlay', () => {
    const { services } = install();
    render(<CommandPaletteHost />);

    press({ key: 'k', code: 'KeyK', ctrlKey: true });
    expect(isCommandPaletteOpen()).toBe(true);

    expect(press(KEYS.run).defaultPrevented).toBe(false);
    expect(services.runWorkflow).not.toHaveBeenCalled();
  });

  it('does nothing for a host-only binding in the cloud editor and gives the key back', () => {
    const installed = install();

    press(KEYS.environment);
    expect(installed.services.togglePanel).toHaveBeenCalledExactlyOnceWith('environments');

    act(() => installed.setContext({ editorMode: true }));

    expect(press(KEYS.environment).defaultPrevented).toBe(false);
    expect(installed.services.togglePanel).toHaveBeenCalledOnce();
  });

  it('runs a visible command on a key that a hidden command was given', () => {
    const installed = install({ editorMode: true });
    act(() => setKeybinding('rail.environment', 'Ctrl+Enter'));

    expect(press(KEYS.run).defaultPrevented).toBe(true);

    expect(installed.services.runWorkflow).toHaveBeenCalledOnce();
    expect(installed.services.togglePanel).not.toHaveBeenCalled();
  });

  it('prefers the command the user put on a key over the one that has it by default', () => {
    const { services } = install();
    act(() => setKeybinding('workflow.export', 'Ctrl+Enter'));

    press(KEYS.run);

    expect(services.openDialog).toHaveBeenCalledExactlyOnceWith('export');
    expect(services.runWorkflow).not.toHaveBeenCalled();
  });

  it('claims the key of a disabled command without running it', () => {
    install();
    const disabled = command('test.disabled', { defaultBinding: 'Mod+J', enabled: () => false });
    register(disabled);

    expect(press({ key: 'j', code: 'KeyJ', ctrlKey: true }).defaultPrevented).toBe(true);
    expect(disabled.run).not.toHaveBeenCalled();
  });

  it('fires every default binding of a command', () => {
    install();
    const both = command('test.both', { defaultBinding: 'Mod+J', altBindings: ['Alt+J'] });
    register(both);

    press({ key: 'j', code: 'KeyJ', ctrlKey: true });
    press({ key: 'j', code: 'KeyJ', altKey: true });

    expect(both.run).toHaveBeenCalledTimes(2);
  });

  it('does nothing while no context is published', () => {
    const { services } = install();
    setCommandContext(null);

    expect(press(KEYS.run).defaultPrevented).toBe(false);
    expect(services.runWorkflow).not.toHaveBeenCalled();
  });
});
