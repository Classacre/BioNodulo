// Every setting the editor stores, with its type and its default: what the
// start of the editor needs of the settings. How the Settings panel shows them
// is in settingRows.ts, which loads with the panel. Adding a setting is one
// entry here and, if it has a row, one there (plus its label strings).
//
// This module is a leaf on the start-up path: it imports nothing.

interface StoredFields<T extends string, V> {
  readonly key: string;
  readonly type: T;
  readonly default: V;
}

export type StoredSettingDefinition =
  | StoredFields<'boolean', boolean>
  | StoredFields<'number', number>
  | StoredFields<'string', string>
  // Any other stored value reads as the default.
  | (StoredFields<'select', string> & { readonly values: readonly string[] })
  // Write-only from the editor: the value goes to the backend and is never
  // kept in the browser. Reads return only whether one is stored.
  | StoredFields<'secret', ''>;

export const STORED_SETTINGS = [
  { key: 'bionodulo.tooltipsEnabled', type: 'boolean', default: true },
  { key: 'bionodulo.notifications.toastDuration', type: 'number', default: 5000 },
  // Off by default: the readout was noise for most people and the poll a
  // steady request to the engine.
  { key: 'bionodulo.ui.showSystemStats', type: 'boolean', default: false },
  { key: 'bionodulo.snapToGrid', type: 'boolean', default: false },
  { key: 'bionodulo.canvas.showGrid', type: 'boolean', default: true },
  { key: 'bionodulo.nodeLibrary.closeAfterAdd', type: 'boolean', default: false },
  { key: 'bionodulo.canvas.showComments', type: 'boolean', default: true },
  { key: 'bionodulo.canvas.debugOverlay', type: 'boolean', default: false },
  { key: 'bionodulo.canvas.gridSize', type: 'number', default: 20 },
  { key: 'bionodulo.viewportLocked', type: 'boolean', default: false },
  { key: 'bionodulo.canvas.edgeType', type: 'select', default: 'bezier', values: ['bezier', 'smoothstep', 'step', 'straight'] },
  { key: 'bionodulo.canvas.edgeArrows', type: 'boolean', default: false },
  { key: 'bionodulo.canvas.edgeAnimated', type: 'boolean', default: false },
  { key: 'bionodulo.canvas.edgeWidth', type: 'number', default: 2 },
  { key: 'bionodulo.canvas.connectionRadius', type: 'number', default: 28 },
  { key: 'bionodulo.canvas.edgeReconnectable', type: 'boolean', default: true },
  { key: 'bionodulo.canvas.nodeShape', type: 'select', default: 'round', values: ['round', 'box', 'card'] },
  { key: 'bionodulo.canvas.nodeRadius', type: 'number', default: 8 },
  { key: 'bionodulo.canvas.nodeShadow', type: 'boolean', default: true },
  { key: 'bionodulo.canvas.backgroundPattern', type: 'select', default: 'auto', values: ['auto', 'dots', 'lines', 'cross', 'none'] },
  { key: 'bionodulo.canvas.showControls', type: 'boolean', default: true },
  { key: 'bionodulo.canvas.nodeFontSize', type: 'number', default: 12 },
  { key: 'bionodulo.canvas.paramDensity', type: 'select', default: 'compact', values: ['compact', 'all'] },
  { key: 'bionodulo.inspector.openOnSelection', type: 'boolean', default: false },
  { key: 'bionodulo.canvas.panOnScroll', type: 'boolean', default: true },
  { key: 'bionodulo.cacheEnabled', type: 'boolean', default: true },
  { key: 'bionodulo.execution.maxWorkers', type: 'number', default: 4 },
  { key: 'bionodulo.execution.maxConcurrentRuns', type: 'number', default: 1 },
  { key: 'bionodulo.execution.contentHashing', type: 'select', default: 'fast', values: ['fast', 'strong', 'off'] },
  { key: 'bionodulo.execution.envIsolation', type: 'select', default: 'auto', values: ['auto', 'always', 'off'] },
  { key: 'bionodulo.execution.timeoutSeconds', type: 'number', default: 3600 },
  { key: 'bionodulo.queueHistorySize', type: 'number', default: 100 },
  { key: 'bionodulo.execution.runRetention', type: 'number', default: 0 },
  { key: 'bionodulo.runs.openOnRun', type: 'boolean', default: false },
  // Off, Run asks before it installs anything (Install and run, Run anyway,
  // Cancel). A new key: the old "prompt before installing" switch only hid a
  // banner, and its stored value (written with every other default) says
  // nothing about whether a person wants installs without a question.
  { key: 'bionodulo.dependencies.installOnRun', type: 'boolean', default: false },
  { key: 'bionodulo.showHiddenFiles', type: 'boolean', default: false },
  { key: 'bionodulo.llm.provider', type: 'select', default: 'openai', values: ['openai', 'anthropic', 'openrouter', 'litellm', 'custom'] },
  { key: 'bionodulo.llm.model', type: 'string', default: 'gpt-4.1-mini' },
  { key: 'bionodulo.llm.baseUrl', type: 'string', default: '' },
  { key: 'bionodulo.llm.apiKey', type: 'secret', default: '' },
  { key: 'bionodulo.llm.temperature', type: 'number', default: 0.2 },
  { key: 'bionodulo.llm.maxTokens', type: 'number', default: 4096 },
  { key: 'bionodulo.ai.allowCodeTools', type: 'boolean', default: false },
  // Without a row in the panel: toggled from commands, menus or dialogs.
  // The id of the private model chosen in the assistant; empty: the first one the website lists.
  { key: 'bionodulo.ai.assistantModel', type: 'string', default: '' },
  { key: 'bionodulo.showMinimap', type: 'boolean', default: true },
  { key: 'bionodulo.linksHidden', type: 'boolean', default: false },
  { key: 'bionodulo.collab.enabled', type: 'boolean', default: false },
] as const satisfies readonly StoredSettingDefinition[];

/** One entry of the table, with its literal key and type. */
export type StoredSetting = (typeof STORED_SETTINGS)[number];

export type SettingKey = StoredSetting['key'];

interface ValueByType {
  boolean: boolean;
  number: number;
  string: string;
  select: string;
  secret: string;
}

export type SettingValue<K extends SettingKey> = ValueByType[Extract<StoredSetting, { key: K }>['type']];

export type SettingValues = { [K in SettingKey]: SettingValue<K> };

const BY_KEY = new Map<string, StoredSettingDefinition>(STORED_SETTINGS.map(definition => [definition.key, definition]));

export const DEFAULT_SETTINGS = Object.freeze(
  Object.fromEntries(STORED_SETTINGS.map(definition => [definition.key, definition.default])),
) as Readonly<SettingValues>;

/** The definition of a stored setting, or undefined for a key the schema does not know. */
export function getSettingDefinition(key: string): StoredSettingDefinition | undefined {
  return BY_KEY.get(key);
}

export const SECRET_SETTING_KEYS: ReadonlySet<string> = new Set(
  STORED_SETTINGS.filter(definition => definition.type === 'secret').map(definition => definition.key),
);
