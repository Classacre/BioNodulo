import { cleanup } from '@testing-library/react';
import { vi, type Mocked } from 'vitest';
import {
  getCommandContext,
  setCommandContext,
  type CommandContext,
  type CommandServices,
} from '../../commands/context';
import { installAppCommands } from '../../commands/definitions';
import { resetAllKeybindings } from '../../state/keybindings';
import type { Workflow } from '../../types';

// One step, so the commands that need something to run or arrange can act.
const TEST_WORKFLOW: Workflow = {
  id: 'wf-test',
  version: '1',
  app: 'bionodulo',
  name: 'Untitled',
  description: '',
  nodes: [{ id: 'step', type: 'string_primitive', position: [0, 0], params: {} }],
  edges: [],
  outputs: [],
};

/** Every editor service as a spy. The ones that return data return empty data. */
export function stubCommandServices(overrides: Partial<CommandServices> = {}): Mocked<CommandServices> {
  const services: CommandServices = {
    runWorkflow: vi.fn(),
    runOnCloud: vi.fn(),
    newWorkflow: vi.fn(),
    closeActiveWorkflow: vi.fn(),
    duplicateActiveWorkflow: vi.fn(),
    renameActiveWorkflow: vi.fn(),
    getActiveWorkflow: vi.fn(() => TEST_WORKFLOW),
    saveSnippet: vi.fn(),
    listSnippets: vi.fn(() => []),
    insertSnippet: vi.fn(),
    clearQueue: vi.fn(),
    clearLogs: vi.fn(),
    openDialog: vi.fn(),
    togglePanel: vi.fn(),
    openNodeSearch: vi.fn(),
    toggleConsole: vi.fn(),
    toggleRunsDrawer: vi.fn(),
    toggleAI: vi.fn(),
    toggleFocusMode: vi.fn(),
    undo: vi.fn(),
    redo: vi.fn(),
    canUndo: vi.fn(() => true),
    canRedo: vi.fn(() => true),
    toggleSetting: vi.fn(),
    addNode: vi.fn(),
    nodeCatalog: vi.fn(() => ({})),
    recentWorkflows: vi.fn(() => []),
    openRecentWorkflow: vi.fn(),
    saveCopy: vi.fn(),
    closedTabs: vi.fn(() => []),
    reopenClosedTab: vi.fn(),
    loadLatest: vi.fn(),
    saveMineAsCopy: vi.fn(),
    importWorkflow: vi.fn(),
    markExported: vi.fn(),
    runSampleSheet: vi.fn(async () => []),
    editNodes: vi.fn(),
    replaceOpenWorkflow: vi.fn(),
    openCloudWorkflow: vi.fn(),
    newCloudWorkflow: vi.fn(),
    cloudRows: vi.fn(() => null),
    ...overrides,
  };
  return services as Mocked<CommandServices>;
}

/** Context fields to start from; `services` lists only the ones to replace. */
export type TestContext = Partial<Omit<CommandContext, 'services'>> & { services?: Partial<CommandServices> };

// Property descriptors, not values: a getter in the patch (a live `canvas` or
// `hasSelection`) has to stay a getter.
function patched(context: CommandContext, patch: object): CommandContext {
  return Object.defineProperties(
    Object.defineProperties({}, Object.getOwnPropertyDescriptors(context)),
    Object.getOwnPropertyDescriptors(patch),
  ) as CommandContext;
}

export interface TestCommands {
  services: Mocked<CommandServices>;
  /** Publish a changed context, the way the shell does after a render. */
  setContext(patch: Partial<Omit<CommandContext, 'services'>>): void;
  /**
   * Unmount what the test rendered, then unregister everything and drop the
   * context and any rebinding. Unmounting first mirrors the shell, which takes
   * its commands with it, and keeps the store resets out of mounted components.
   */
  dispose(): void;
}

/**
 * What the shell does on mount, for a test: the built-in commands, the palette
 * providers and the key listener, with a desktop-editor context whose services
 * are spies. Call `dispose` when the test ends.
 */
export function installTestCommands(initial: TestContext = {}): TestCommands {
  const uninstall = installAppCommands();
  const services = stubCommandServices(initial.services);
  const base = patched(patched({
    editorMode: false,
    isDesktop: false,
    signedIn: false,
    focusMode: false,
    submittingRun: false,
    readOnlyViewer: false,
    activeWorkflowId: 'wf-test',
    hasSelection: false,
    canvas: null,
    services,
  }, initial), { services });
  setCommandContext(base);
  return {
    services,
    setContext(patch) {
      setCommandContext(patched(getCommandContext() ?? base, patch));
    },
    dispose() {
      cleanup();
      uninstall();
      setCommandContext(null);
      resetAllKeybindings();
    },
  };
}
