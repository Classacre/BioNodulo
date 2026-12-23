// The one table of editor settings. Defaults, typed reads, the Settings panel
// rows and its search are all derived from SETTINGS, so adding a setting is one
// entry here (plus its label strings in the locale files).
//
// This module is a leaf: the settings store imports it at start-up (the toast
// service and tooltips read settings), so it must not import React components,
// the toast service or anything else that would pull the panel into that path.
// Custom rows are therefore named by id and resolved by the panel.

export type SettingsSectionId =
  | 'appearance'
  | 'canvas'
  | 'collaboration'
  | 'cache'
  | 'execution'
  | 'files'
  | 'ai'
  | 'telemetry';

export const SETTINGS_SECTIONS: ReadonlyArray<{ id: SettingsSectionId; titleKey: string }> = [
  { id: 'appearance', titleKey: 'settings.section.appearance' },
  { id: 'canvas', titleKey: 'settings.section.canvas' },
  { id: 'collaboration', titleKey: 'settings.section.collaboration' },
  { id: 'cache', titleKey: 'settings.section.cache' },
  { id: 'execution', titleKey: 'settings.section.execution' },
  { id: 'files', titleKey: 'settings.section.files' },
  { id: 'ai', titleKey: 'settings.section.aiAssistant' },
  { id: 'telemetry', titleKey: 'settings.section.telemetry' },
];

/** What decides whether a row is offered right now. */
export interface SettingsContext {
  /** The hosted cloud editor: no local host, no settings backend. */
  editorMode: boolean;
  /** A collaboration room is active in this browser. */
  collabActive: boolean;
  /** The active room has a share link to show. */
  hasShareLink: boolean;
  /** The editor runs inside the desktop app. */
  desktop: boolean;
}

/** Rows that need bespoke UI; the panel maps each id to a component. */
export type CustomRowId =
  | 'language'
  | 'palette'
  | 'paletteMaker'
  | 'collabMode'
  | 'collabCreate'
  | 'collabJoin'
  | 'collabCurrentLink'
  | 'collabStop'
  | 'cacheClear'
  | 'localExecution'
  | 'telemetryRecord'
  | 'telemetryBuffer';

export interface SelectOption {
  value: string;
  /** Translation key; omitted for proper names that are not translated. */
  labelKey?: string;
  label?: string;
}

interface CommonFields<K extends string> {
  key: K;
  /** Where the row appears. A stored setting without a section has no row. */
  section?: SettingsSectionId;
  labelKey?: string;
  descriptionKey?: string;
  /** Extra English search terms; search also matches the translated label and description. */
  aliases?: readonly string[];
  /** Offer the row only when this holds. */
  when?: (ctx: SettingsContext) => boolean;
}

export interface BooleanSetting<K extends string = string> extends CommonFields<K> {
  type: 'boolean';
  default: boolean;
}

export interface NumberSetting<K extends string = string> extends CommonFields<K> {
  type: 'number';
  default: number;
  min?: number;
  max?: number;
  step?: number;
  /** A slider applies while dragging; an input applies on blur or Enter. */
  control?: 'input' | 'slider';
  /** Stored value divided by this is what the row shows (milliseconds shown as seconds). */
  displayScale?: number;
}

export interface StringSetting<K extends string = string> extends CommonFields<K> {
  type: 'string';
  default: string;
  placeholderKey?: string;
}

export interface SelectSetting<K extends string = string> extends CommonFields<K> {
  type: 'select';
  default: string;
  options: readonly SelectOption[];
}

/**
 * Write-only from the editor: the value goes to the backend and is never kept
 * in the browser. Reads return only whether one is stored.
 */
export interface SecretSetting<K extends string = string> extends CommonFields<K> {
  type: 'secret';
  default: '';
  placeholderKey?: string;
}

export interface CustomSetting<K extends string = string> extends CommonFields<K> {
  type: 'custom';
  row: CustomRowId;
}

export type SettingDefinition<K extends string = string> =
  | BooleanSetting<K>
  | NumberSetting<K>
  | StringSetting<K>
  | SelectSetting<K>
  | SecretSetting<K>
  | CustomSetting<K>;

export type StoredSettingDefinition = Exclude<SettingDefinition, CustomSetting>;

export function defineSetting<const D extends SettingDefinition>(definition: D): D {
  return definition;
}

const hostOnly = (ctx: SettingsContext) => !ctx.editorMode;

export const SETTINGS = [
  // Appearance: the theme first, as what people open this section for.
  defineSetting({
    key: 'appearance.palette', section: 'appearance', type: 'custom', row: 'palette',
    labelKey: 'settings.palette', descriptionKey: 'settings.appearance.paletteDescription',
    aliases: ['theme', 'color', 'swatch', 'dark', 'light', 'export', 'import'],
  }),
  defineSetting({
    key: 'bionodulo.tooltipsEnabled', section: 'appearance', type: 'boolean', default: true,
    labelKey: 'settings.appearance.tooltips', descriptionKey: 'settings.appearance.tooltipsDescription',
    aliases: ['hint', 'hover', 'help', 'tooltip', 'cursor'],
  }),
  defineSetting({
    key: 'appearance.language', section: 'appearance', type: 'custom', row: 'language',
    labelKey: 'settings.appearance.language', descriptionKey: 'settings.appearance.languageDescription',
    aliases: ['language', 'locale', 'english', 'spanish', 'translation'],
  }),
  defineSetting({
    key: 'bionodulo.notifications.toastDuration', section: 'appearance', type: 'number', default: 5000,
    min: 1, max: 60, displayScale: 1000,
    labelKey: 'settings.appearance.toastDuration', descriptionKey: 'settings.appearance.toastDurationDescription',
    aliases: ['notification', 'toast', 'duration', 'timeout'],
  }),
  defineSetting({
    // Off by default: the readout was noise for most people and the poll a
    // steady request to the engine. The cloud editor has no host to measure.
    key: 'bionodulo.ui.showSystemStats', section: 'appearance', type: 'boolean', default: false,
    labelKey: 'settings.appearance.showSystemStats', descriptionKey: 'settings.appearance.showSystemStatsDescription',
    aliases: ['cpu', 'memory', 'ram', 'gpu', 'system', 'stats', 'load', 'status'],
    when: hostOnly,
  }),
  defineSetting({
    key: 'appearance.paletteMaker', section: 'appearance', type: 'custom', row: 'paletteMaker',
    labelKey: 'settings.appearance.makerTitle', descriptionKey: 'settings.appearance.makerDescription',
    aliases: ['palette', 'maker', 'custom', 'theme', 'color'],
  }),

  // Canvas
  defineSetting({
    key: 'bionodulo.snapToGrid', section: 'canvas', type: 'boolean', default: false,
    labelKey: 'settings.snapToGrid', descriptionKey: 'settings.canvas.snapToGridDescription',
    aliases: ['grid', 'alignment'],
  }),
  defineSetting({
    key: 'bionodulo.canvas.showGrid', section: 'canvas', type: 'boolean', default: true,
    labelKey: 'settings.canvas.showGrid', descriptionKey: 'settings.canvas.showGridDescription',
    aliases: ['grid', 'dots', 'background'],
  }),
  defineSetting({
    key: 'bionodulo.nodeLibrary.closeAfterAdd', section: 'canvas', type: 'boolean', default: false,
    labelKey: 'settings.canvas.closeLibraryAfterAdd', descriptionKey: 'settings.canvas.closeLibraryAfterAddDescription',
    aliases: ['node', 'library', 'panel', 'close', 'after', 'add', 'space'],
  }),
  defineSetting({
    key: 'bionodulo.canvas.showComments', section: 'canvas', type: 'boolean', default: true,
    labelKey: 'settings.canvas.showComments', descriptionKey: 'settings.canvas.showCommentsDescription',
    aliases: ['comments', 'pins', 'notes', 'annotations'],
  }),
  defineSetting({
    key: 'bionodulo.canvas.debugOverlay', section: 'canvas', type: 'boolean', default: false,
    labelKey: 'settings.canvas.debugOverlay', descriptionKey: 'settings.canvas.debugOverlayDescription',
    aliases: ['debug', 'devtools', 'inspector', 'node', 'info'],
  }),
  defineSetting({
    key: 'bionodulo.canvas.gridSize', section: 'canvas', type: 'number', default: 20, min: 4, max: 200, step: 2,
    labelKey: 'settings.canvas.gridSize', descriptionKey: 'settings.canvas.gridSizeDescription',
    aliases: ['grid', 'size', 'spacing', 'snap'],
  }),
  defineSetting({
    key: 'bionodulo.viewportLocked', section: 'canvas', type: 'boolean', default: false,
    labelKey: 'settings.canvas.lockViewport', descriptionKey: 'settings.canvas.lockViewportDescription',
    aliases: ['zoom', 'pan', 'camera'],
  }),
  defineSetting({
    key: 'bionodulo.canvas.edgeType', section: 'canvas', type: 'select', default: 'bezier',
    options: [
      { value: 'bezier', labelKey: 'settings.canvas.edgeBezier' },
      { value: 'smoothstep', labelKey: 'settings.canvas.edgeSmoothstep' },
      { value: 'step', labelKey: 'settings.canvas.edgeStep' },
      { value: 'straight', labelKey: 'settings.canvas.edgeStraight' },
    ],
    labelKey: 'settings.canvas.edgeType', descriptionKey: 'settings.canvas.edgeTypeDescription',
    aliases: ['connection', 'edge', 'shape', 'curve', 'bezier', 'smoothstep', 'step', 'straight'],
  }),
  defineSetting({
    key: 'bionodulo.canvas.edgeArrows', section: 'canvas', type: 'boolean', default: false,
    labelKey: 'settings.canvas.edgeArrows', descriptionKey: 'settings.canvas.edgeArrowsDescription',
    aliases: ['arrow', 'marker', 'direction', 'edge', 'head'],
  }),
  defineSetting({
    key: 'bionodulo.canvas.edgeAnimated', section: 'canvas', type: 'boolean', default: false,
    labelKey: 'settings.canvas.edgeAnimated', descriptionKey: 'settings.canvas.edgeAnimatedDescription',
    aliases: ['animated', 'flowing', 'dashes', 'edge', 'moving'],
  }),
  defineSetting({
    key: 'bionodulo.canvas.edgeWidth', section: 'canvas', type: 'number', default: 2, min: 1, max: 8, step: 1, control: 'slider',
    labelKey: 'settings.canvas.edgeWidth', descriptionKey: 'settings.canvas.edgeWidthDescription',
    aliases: ['width', 'thickness', 'edge', 'stroke'],
  }),
  defineSetting({
    key: 'bionodulo.canvas.connectionRadius', section: 'canvas', type: 'number', default: 28, min: 8, max: 80, step: 2, control: 'slider',
    labelKey: 'settings.canvas.connectionRadius', descriptionKey: 'settings.canvas.connectionRadiusDescription',
    aliases: ['connection', 'snap', 'radius', 'grab', 'port', 'area'],
  }),
  defineSetting({
    key: 'bionodulo.canvas.edgeReconnectable', section: 'canvas', type: 'boolean', default: true,
    labelKey: 'settings.canvas.edgeReconnectable', descriptionKey: 'settings.canvas.edgeReconnectableDescription',
    aliases: ['reconnect', 'drag', 'connection', 'edge', 'endpoint', 'detach', 'delete'],
  }),
  defineSetting({
    key: 'bionodulo.canvas.nodeShape', section: 'canvas', type: 'select', default: 'round',
    options: [
      { value: 'round', labelKey: 'settings.canvas.nodeShapeRound' },
      { value: 'box', labelKey: 'settings.canvas.nodeShapeBox' },
      { value: 'card', labelKey: 'settings.canvas.nodeShapeCard' },
    ],
    labelKey: 'settings.canvas.nodeShape', descriptionKey: 'settings.canvas.nodeShapeDescription',
    aliases: ['node', 'shape', 'rounded', 'box', 'card', 'corners'],
  }),
  defineSetting({
    key: 'bionodulo.canvas.nodeRadius', section: 'canvas', type: 'number', default: 8, min: 0, max: 24, step: 1, control: 'slider',
    labelKey: 'settings.canvas.nodeRadius', descriptionKey: 'settings.canvas.nodeRadiusDescription',
    aliases: ['corner', 'radius', 'rounded', 'node'],
  }),
  defineSetting({
    key: 'bionodulo.canvas.nodeShadow', section: 'canvas', type: 'boolean', default: true,
    labelKey: 'settings.canvas.nodeShadow', descriptionKey: 'settings.canvas.nodeShadowDescription',
    aliases: ['node', 'shadow', 'depth', 'flat'],
  }),
  defineSetting({
    key: 'bionodulo.canvas.backgroundPattern', section: 'canvas', type: 'select', default: 'auto',
    options: [
      { value: 'auto', labelKey: 'settings.canvas.backgroundAuto' },
      { value: 'dots', labelKey: 'settings.canvas.backgroundDots' },
      { value: 'lines', labelKey: 'settings.canvas.backgroundLines' },
      { value: 'cross', labelKey: 'settings.canvas.backgroundCross' },
      { value: 'none', labelKey: 'settings.canvas.backgroundNone' },
    ],
    labelKey: 'settings.canvas.backgroundPattern', descriptionKey: 'settings.canvas.backgroundPatternDescription',
    aliases: ['background', 'pattern', 'dots', 'lines', 'cross', 'grid', 'mesh'],
  }),
  defineSetting({
    key: 'bionodulo.canvas.showControls', section: 'canvas', type: 'boolean', default: true,
    labelKey: 'settings.canvas.showControls', descriptionKey: 'settings.canvas.showControlsDescription',
    aliases: ['controls', 'zoom', 'buttons', 'toolbar'],
  }),
  defineSetting({
    key: 'bionodulo.canvas.nodeFontSize', section: 'canvas', type: 'number', default: 12, min: 9, max: 18, step: 1, control: 'slider',
    labelKey: 'settings.canvas.nodeFontSize', descriptionKey: 'settings.canvas.nodeFontSizeDescription',
    aliases: ['font', 'size', 'text', 'node', 'label'],
  }),
  defineSetting({
    key: 'bionodulo.canvas.paramDensity', section: 'canvas', type: 'select', default: 'compact',
    options: [
      { value: 'compact', labelKey: 'settings.canvas.paramDensityCompact' },
      { value: 'all', labelKey: 'settings.canvas.paramDensityAll' },
    ],
    labelKey: 'settings.canvas.paramDensity', descriptionKey: 'settings.canvas.paramDensityDescription',
    aliases: ['parameters', 'fields', 'widgets', 'advanced', 'more', 'optional', 'node'],
  }),
  defineSetting({
    key: 'bionodulo.inspector.openOnSelection', section: 'canvas', type: 'boolean', default: false,
    labelKey: 'settings.canvas.inspectorOnSelection', descriptionKey: 'settings.canvas.inspectorOnSelectionDescription',
    aliases: ['inspector', 'properties', 'parameters', 'panel', 'select', 'selection', 'open'],
  }),
  defineSetting({
    key: 'bionodulo.canvas.panOnScroll', section: 'canvas', type: 'boolean', default: true,
    labelKey: 'settings.canvas.panOnScroll', descriptionKey: 'settings.canvas.panOnScrollDescription',
    aliases: ['scroll', 'pan', 'zoom', 'wheel', 'mouse'],
  }),

  // Collaboration
  defineSetting({
    key: 'collaboration.mode', section: 'collaboration', type: 'custom', row: 'collabMode',
    labelKey: 'settings.collaboration.mode', descriptionKey: 'settings.collaboration.modeDescription',
    aliases: ['yjs', 'collab', 'share', 'multi-user', 'offline'],
  }),
  defineSetting({
    key: 'collaboration.create', section: 'collaboration', type: 'custom', row: 'collabCreate',
    labelKey: 'settings.collaboration.createLink', descriptionKey: 'settings.collaboration.createLinkDescription',
    aliases: ['server', 'create', 'host', 'link', 'invite'],
  }),
  defineSetting({
    key: 'collaboration.join', section: 'collaboration', type: 'custom', row: 'collabJoin',
    labelKey: 'settings.collaboration.joinLink', descriptionKey: 'settings.collaboration.joinLinkDescription',
    aliases: ['server', 'join', 'link', 'invite'],
  }),
  defineSetting({
    key: 'collaboration.currentLink', section: 'collaboration', type: 'custom', row: 'collabCurrentLink',
    labelKey: 'settings.collaboration.currentLink', descriptionKey: 'settings.collaboration.currentLinkDescription',
    aliases: ['server', 'share', 'copy', 'link'],
    when: ctx => ctx.collabActive && ctx.hasShareLink,
  }),
  defineSetting({
    key: 'collaboration.stop', section: 'collaboration', type: 'custom', row: 'collabStop',
    labelKey: 'settings.collaboration.stopCollaboration', descriptionKey: 'settings.collaboration.stopCollaborationDescription',
    aliases: ['server', 'stop', 'leave', 'disconnect', 'offline'],
    when: ctx => ctx.collabActive,
  }),

  // Cache: the result cache lives on the local host, like the cache commands.
  defineSetting({
    key: 'bionodulo.cacheEnabled', section: 'cache', type: 'boolean', default: true,
    labelKey: 'settings.cache.enableCache', descriptionKey: 'settings.cache.enableCacheDescription',
    aliases: ['cache', 'memoize'],
    when: hostOnly,
  }),
  defineSetting({
    key: 'cache.clear', section: 'cache', type: 'custom', row: 'cacheClear',
    labelKey: 'settings.clearCache', descriptionKey: 'settings.cache.clearCacheDescription',
    aliases: ['delete', 'clear', 'purge', 'cache'],
    when: hostOnly,
  }),

  // Execution: the desktop app's local execution, then what the local engine
  // reads, except the last two, which the editor reads when a run starts.
  defineSetting({
    key: 'desktop.localExecution', section: 'execution', type: 'custom', row: 'localExecution',
    labelKey: 'settings.execution.localExecution', descriptionKey: 'settings.execution.localExecutionDescription',
    aliases: ['local', 'wsl', 'linux', 'desktop', 'setup', 'engine', 'computer'],
    when: ctx => ctx.desktop,
  }),
  defineSetting({
    key: 'bionodulo.execution.maxWorkers', section: 'execution', type: 'number', default: 4, min: 1, max: 64,
    labelKey: 'settings.execution.maxWorkers', descriptionKey: 'settings.execution.maxWorkersDescription',
    aliases: ['parallel', 'workers', 'concurrency', 'nodes'],
    when: hostOnly,
  }),
  defineSetting({
    key: 'bionodulo.execution.maxConcurrentRuns', section: 'execution', type: 'number', default: 1, min: 1, max: 8,
    labelKey: 'settings.execution.maxConcurrentRuns', descriptionKey: 'settings.execution.maxConcurrentRunsDescription',
    aliases: ['parallel', 'concurrency', 'runs', 'queue'],
    when: hostOnly,
  }),
  defineSetting({
    key: 'bionodulo.execution.contentHashing', section: 'execution', type: 'select', default: 'fast',
    options: [
      { value: 'fast', labelKey: 'settings.execution.contentHashingFast' },
      { value: 'strong', labelKey: 'settings.execution.contentHashingStrong' },
      { value: 'off', labelKey: 'settings.execution.contentHashingOff' },
    ],
    labelKey: 'settings.execution.contentHashing', descriptionKey: 'settings.execution.contentHashingDescription',
    aliases: ['hash', 'cache', 'key', 'content', 'fingerprint'],
    when: hostOnly,
  }),
  defineSetting({
    key: 'bionodulo.execution.envIsolation', section: 'execution', type: 'select', default: 'auto',
    options: [
      { value: 'auto', labelKey: 'settings.execution.envIsolationAuto' },
      { value: 'always', labelKey: 'settings.execution.envIsolationAlways' },
      { value: 'off', labelKey: 'settings.execution.envIsolationOff' },
    ],
    labelKey: 'settings.execution.envIsolation', descriptionKey: 'settings.execution.envIsolationDescription',
    aliases: ['environment', 'isolation', 'conda', 'pixi', 'container'],
    when: hostOnly,
  }),
  defineSetting({
    key: 'bionodulo.execution.timeoutSeconds', section: 'execution', type: 'number', default: 3600, min: 1,
    labelKey: 'settings.execution.timeoutSeconds', descriptionKey: 'settings.execution.timeoutSecondsDescription',
    aliases: ['timeout', 'seconds', 'limit'],
    when: hostOnly,
  }),
  defineSetting({
    key: 'bionodulo.queueHistorySize', section: 'execution', type: 'number', default: 100, min: 1,
    labelKey: 'settings.execution.queueHistorySize', descriptionKey: 'settings.execution.queueHistorySizeDescription',
    aliases: ['queue', 'history'],
    when: hostOnly,
  }),
  defineSetting({
    key: 'bionodulo.execution.runRetention', section: 'execution', type: 'number', default: 0, min: 0,
    labelKey: 'settings.execution.runRetention', descriptionKey: 'settings.execution.runRetentionDescription',
    aliases: ['history', 'logs', 'keep', 'delete', 'prune', 'disk'],
    when: hostOnly,
  }),
  defineSetting({
    key: 'bionodulo.runs.openOnRun', section: 'execution', type: 'boolean', default: false,
    labelKey: 'settings.execution.openRunsOnRun', descriptionKey: 'settings.execution.openRunsOnRunDescription',
    aliases: ['runs', 'queue', 'history', 'drawer', 'panel', 'open', 'start'],
  }),
  // Off, Run asks before it installs anything (Install and run, Run anyway,
  // Cancel). A new key: the old "prompt before installing" switch only hid a
  // banner, and its stored value (written with every other default) says
  // nothing about whether a person wants installs without a question.
  defineSetting({
    key: 'bionodulo.dependencies.installOnRun', section: 'execution', type: 'boolean', default: false,
    labelKey: 'settings.execution.installOnRun', descriptionKey: 'settings.execution.installOnRunDescription',
    aliases: ['dependencies', 'install', 'prompt', 'tools', 'deps', 'missing'],
    when: hostOnly,
  }),

  // Files
  defineSetting({
    key: 'bionodulo.showHiddenFiles', section: 'files', type: 'boolean', default: false,
    labelKey: 'settings.files.showHiddenFiles', descriptionKey: 'settings.files.showHiddenFilesDescription',
    aliases: ['dotfiles', 'hidden'],
  }),

  // AI assistant: the local backend's provider. The cloud editor uses the hosted AI.
  defineSetting({
    key: 'bionodulo.llm.provider', section: 'ai', type: 'select', default: 'openai',
    options: [
      { value: 'openai', label: 'OpenAI' },
      { value: 'anthropic', label: 'Anthropic' },
      { value: 'openrouter', label: 'OpenRouter' },
      { value: 'litellm', labelKey: 'settings.ai.providerOptions.litellm' },
      { value: 'custom', labelKey: 'settings.ai.providerOptions.custom' },
    ],
    labelKey: 'settings.ai.provider', descriptionKey: 'settings.ai.providerDescription',
    aliases: ['openai', 'anthropic', 'claude', 'openrouter', 'litellm', 'proxy', 'custom', 'llm', 'ai'],
    when: hostOnly,
  }),
  defineSetting({
    key: 'bionodulo.llm.model', section: 'ai', type: 'string', default: 'gpt-4.1-mini',
    labelKey: 'settings.ai.model', descriptionKey: 'settings.ai.modelDescription',
    aliases: ['model', 'gpt', 'claude', 'gemini', 'groq', 'mistral', 'ollama', 'openrouter', 'litellm'],
    when: hostOnly,
  }),
  defineSetting({
    key: 'bionodulo.llm.baseUrl', section: 'ai', type: 'string', default: '',
    placeholderKey: 'settings.ai.baseUrlPlaceholder',
    labelKey: 'settings.ai.baseUrl', descriptionKey: 'settings.ai.baseUrlDescription',
    aliases: ['endpoint', 'url', 'proxy', 'litellm', 'openai', 'compatible', 'base'],
    when: hostOnly,
  }),
  defineSetting({
    key: 'bionodulo.llm.apiKey', section: 'ai', type: 'secret', default: '',
    placeholderKey: 'settings.ai.apiKeyPlaceholder',
    labelKey: 'settings.ai.apiKey', descriptionKey: 'settings.ai.apiKeyDescription',
    aliases: ['secret', 'token', 'api', 'key'],
    when: hostOnly,
  }),
  defineSetting({
    key: 'bionodulo.llm.temperature', section: 'ai', type: 'number', default: 0.2, min: 0, max: 2, step: 0.1,
    labelKey: 'settings.ai.temperature', descriptionKey: 'settings.ai.temperatureDescription',
    aliases: ['temperature', 'creativity'],
    when: hostOnly,
  }),
  defineSetting({
    key: 'bionodulo.llm.maxTokens', section: 'ai', type: 'number', default: 4096, min: 256, max: 32768, step: 256,
    labelKey: 'settings.ai.maxTokens', descriptionKey: 'settings.ai.maxTokensDescription',
    aliases: ['max', 'tokens', 'context', 'output', 'limit'],
    when: hostOnly,
  }),
  defineSetting({
    key: 'bionodulo.ai.allowCodeTools', section: 'ai', type: 'boolean', default: false,
    labelKey: 'settings.ai.allowCodeTools', descriptionKey: 'settings.ai.allowCodeToolsDescription',
    aliases: ['code', 'custom', 'nodes', 'skills', 'tools', 'feynman', 'safety'],
    when: hostOnly,
  }),

  // Telemetry: a local ring buffer with its own storage.
  defineSetting({
    key: 'telemetry.record', section: 'telemetry', type: 'custom', row: 'telemetryRecord',
    labelKey: 'settings.telemetryPanel.recordDiagnosticEvents',
    descriptionKey: 'settings.telemetryPanel.recordDiagnosticEventsDescription',
    aliases: ['telemetry', 'diagnostics', 'analytics', 'debug'],
  }),
  defineSetting({
    key: 'telemetry.buffer', section: 'telemetry', type: 'custom', row: 'telemetryBuffer',
    labelKey: 'settings.telemetryPanel.buffer',
    aliases: ['telemetry', 'buffer', 'events', 'export'],
  }),

  // Stored settings without a row: toggled from commands, menus or dialogs.
  defineSetting({ key: 'bionodulo.showMinimap', type: 'boolean', default: true }),
  defineSetting({ key: 'bionodulo.linksHidden', type: 'boolean', default: false }),
  defineSetting({ key: 'bionodulo.collab.enabled', type: 'boolean', default: false }),
];

/** One entry of the table, with its literal key and type. */
export type SettingEntry = (typeof SETTINGS)[number];

/** The entries that have a row in the Settings panel. */
export type SettingRow = Extract<SettingEntry, { section: SettingsSectionId }>;

type AnySetting = SettingEntry;

export type SettingKey = Exclude<AnySetting, { type: 'custom' }>['key'];

interface ValueByType {
  boolean: boolean;
  number: number;
  string: string;
  select: string;
  secret: string;
}

export type SettingValue<K extends SettingKey> = ValueByType[Extract<AnySetting, { key: K }>['type'] & keyof ValueByType];

export type SettingValues = { [K in SettingKey]: SettingValue<K> };

function isStored(definition: SettingDefinition): definition is StoredSettingDefinition {
  return definition.type !== 'custom';
}

const STORED: readonly StoredSettingDefinition[] = (SETTINGS as readonly SettingDefinition[]).filter(isStored);

const BY_KEY = new Map<string, StoredSettingDefinition>(STORED.map(definition => [definition.key, definition]));

export const DEFAULT_SETTINGS = Object.freeze(
  Object.fromEntries(STORED.map(definition => [definition.key, definition.default])),
) as Readonly<SettingValues>;

/** The definition of a stored setting, or undefined for a key the schema does not know. */
export function getSettingDefinition(key: string): StoredSettingDefinition | undefined {
  return BY_KEY.get(key);
}

export const SECRET_SETTING_KEYS: ReadonlySet<string> = new Set(
  STORED.filter(definition => definition.type === 'secret').map(definition => definition.key),
);

/** What every row has, whatever its type. */
export type SettingRowDefinition = SettingDefinition & { section: SettingsSectionId; labelKey: string };

function isRow(entry: SettingEntry): entry is SettingRow {
  return 'section' in entry;
}

/** Rows offered in this context, in panel order. */
export function settingRows(ctx: SettingsContext): SettingRow[] {
  return SETTINGS.filter(isRow).filter(row => !('when' in row) || row.when(ctx));
}

/**
 * Every query word must occur in the row's translated label, description or
 * English aliases, so a search works in any interface language.
 */
export function settingMatches(row: SettingRowDefinition, query: string, translate: (key: string) => string): boolean {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return true;
  const haystack = [
    translate(row.labelKey),
    row.descriptionKey ? translate(row.descriptionKey) : '',
    ...(row.aliases ?? []),
  ].join(' ').toLowerCase();
  return words.every(word => haystack.includes(word));
}
