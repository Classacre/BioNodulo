// The rows of the Settings panel: section, label, search terms and control of
// each. It loads with the panel; what a setting stores (type and default) is in
// schema.ts, which is start-up code and must not import this file.
import type { StoredSetting } from './schema';
import '../i18n/locales/en-surfaces/settings';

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
  section: SettingsSectionId;
  labelKey: string;
  descriptionKey?: string;
  /** Extra English search terms; search also matches the translated label and description. */
  aliases?: readonly string[];
  /** Offer the row only when this holds. */
  when?: (ctx: SettingsContext) => boolean;
}

export interface BooleanSetting<K extends string = string> extends CommonFields<K> {
  type: 'boolean';
}

export interface NumberSetting<K extends string = string> extends CommonFields<K> {
  type: 'number';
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
  placeholderKey?: string;
}

export interface SelectSetting<K extends string = string> extends CommonFields<K> {
  type: 'select';
  options: readonly SelectOption[];
}

export interface SecretSetting<K extends string = string> extends CommonFields<K> {
  type: 'secret';
  placeholderKey?: string;
}

export interface CustomSetting<K extends string = string> extends CommonFields<K> {
  type: 'custom';
  row: CustomRowId;
}

/** What every row has, whatever its type. */
export type SettingRowDefinition =
  | BooleanSetting
  | NumberSetting
  | StringSetting
  | SelectSetting
  | SecretSetting
  | CustomSetting;

interface RowByType {
  boolean: BooleanSetting;
  number: NumberSetting;
  string: StringSetting;
  select: SelectSetting;
  secret: SecretSetting;
}

/** A row of a stored setting has that setting's key and type; a custom row stores nothing. */
type RowOf<S extends StoredSetting> = S extends StoredSetting ? RowByType[S['type']] & { key: S['key'] } : never;

function defineRow<const D extends RowOf<StoredSetting> | CustomSetting>(row: D): D {
  return row;
}

const hostOnly = (ctx: SettingsContext) => !ctx.editorMode;

export const SETTING_ROWS = [
  // Appearance: the theme first, as what people open this section for.
  defineRow({
    key: 'appearance.palette', section: 'appearance', type: 'custom', row: 'palette',
    labelKey: 'settings.palette', descriptionKey: 'settings.appearance.paletteDescription',
    aliases: ['theme', 'color', 'swatch', 'dark', 'light', 'export', 'import'],
  }),
  defineRow({
    key: 'bionodulo.tooltipsEnabled', section: 'appearance', type: 'boolean',
    labelKey: 'settings.appearance.tooltips', descriptionKey: 'settings.appearance.tooltipsDescription',
    aliases: ['hint', 'hover', 'help', 'tooltip', 'cursor'],
  }),
  defineRow({
    key: 'appearance.language', section: 'appearance', type: 'custom', row: 'language',
    labelKey: 'settings.appearance.language', descriptionKey: 'settings.appearance.languageDescription',
    aliases: ['language', 'locale', 'english', 'spanish', 'translation'],
  }),
  defineRow({
    key: 'bionodulo.notifications.toastDuration', section: 'appearance', type: 'number',
    min: 1, max: 60, displayScale: 1000,
    labelKey: 'settings.appearance.toastDuration', descriptionKey: 'settings.appearance.toastDurationDescription',
    aliases: ['notification', 'toast', 'duration', 'timeout'],
  }),
  defineRow({
    // The cloud editor has no host to measure.
    key: 'bionodulo.ui.showSystemStats', section: 'appearance', type: 'boolean',
    labelKey: 'settings.appearance.showSystemStats', descriptionKey: 'settings.appearance.showSystemStatsDescription',
    aliases: ['cpu', 'memory', 'ram', 'gpu', 'system', 'stats', 'load', 'status'],
    when: hostOnly,
  }),
  defineRow({
    key: 'appearance.paletteMaker', section: 'appearance', type: 'custom', row: 'paletteMaker',
    labelKey: 'settings.appearance.makerTitle', descriptionKey: 'settings.appearance.makerDescription',
    aliases: ['palette', 'maker', 'custom', 'theme', 'color'],
  }),

  // Canvas
  defineRow({
    key: 'bionodulo.snapToGrid', section: 'canvas', type: 'boolean',
    labelKey: 'settings.snapToGrid', descriptionKey: 'settings.canvas.snapToGridDescription',
    aliases: ['grid', 'alignment'],
  }),
  defineRow({
    key: 'bionodulo.canvas.showGrid', section: 'canvas', type: 'boolean',
    labelKey: 'settings.canvas.showGrid', descriptionKey: 'settings.canvas.showGridDescription',
    aliases: ['grid', 'dots', 'background'],
  }),
  defineRow({
    key: 'bionodulo.nodeLibrary.closeAfterAdd', section: 'canvas', type: 'boolean',
    labelKey: 'settings.canvas.closeLibraryAfterAdd', descriptionKey: 'settings.canvas.closeLibraryAfterAddDescription',
    aliases: ['node', 'library', 'panel', 'close', 'after', 'add', 'space'],
  }),
  defineRow({
    key: 'bionodulo.canvas.showComments', section: 'canvas', type: 'boolean',
    labelKey: 'settings.canvas.showComments', descriptionKey: 'settings.canvas.showCommentsDescription',
    aliases: ['comments', 'pins', 'notes', 'annotations'],
  }),
  defineRow({
    key: 'bionodulo.canvas.debugOverlay', section: 'canvas', type: 'boolean',
    labelKey: 'settings.canvas.debugOverlay', descriptionKey: 'settings.canvas.debugOverlayDescription',
    aliases: ['debug', 'devtools', 'inspector', 'node', 'info'],
  }),
  defineRow({
    key: 'bionodulo.canvas.gridSize', section: 'canvas', type: 'number', min: 4, max: 200, step: 2,
    labelKey: 'settings.canvas.gridSize', descriptionKey: 'settings.canvas.gridSizeDescription',
    aliases: ['grid', 'size', 'spacing', 'snap'],
  }),
  defineRow({
    key: 'bionodulo.viewportLocked', section: 'canvas', type: 'boolean',
    labelKey: 'settings.canvas.lockViewport', descriptionKey: 'settings.canvas.lockViewportDescription',
    aliases: ['zoom', 'pan', 'camera'],
  }),
  defineRow({
    key: 'bionodulo.canvas.edgeType', section: 'canvas', type: 'select',
    options: [
      { value: 'bezier', labelKey: 'settings.canvas.edgeBezier' },
      { value: 'smoothstep', labelKey: 'settings.canvas.edgeSmoothstep' },
      { value: 'step', labelKey: 'settings.canvas.edgeStep' },
      { value: 'straight', labelKey: 'settings.canvas.edgeStraight' },
    ],
    labelKey: 'settings.canvas.edgeType', descriptionKey: 'settings.canvas.edgeTypeDescription',
    aliases: ['connection', 'edge', 'shape', 'curve', 'bezier', 'smoothstep', 'step', 'straight'],
  }),
  defineRow({
    key: 'bionodulo.canvas.edgeArrows', section: 'canvas', type: 'boolean',
    labelKey: 'settings.canvas.edgeArrows', descriptionKey: 'settings.canvas.edgeArrowsDescription',
    aliases: ['arrow', 'marker', 'direction', 'edge', 'head'],
  }),
  defineRow({
    key: 'bionodulo.canvas.edgeAnimated', section: 'canvas', type: 'boolean',
    labelKey: 'settings.canvas.edgeAnimated', descriptionKey: 'settings.canvas.edgeAnimatedDescription',
    aliases: ['animated', 'flowing', 'dashes', 'edge', 'moving'],
  }),
  defineRow({
    key: 'bionodulo.canvas.edgeWidth', section: 'canvas', type: 'number', min: 1, max: 8, step: 1, control: 'slider',
    labelKey: 'settings.canvas.edgeWidth', descriptionKey: 'settings.canvas.edgeWidthDescription',
    aliases: ['width', 'thickness', 'edge', 'stroke'],
  }),
  defineRow({
    key: 'bionodulo.canvas.connectionRadius', section: 'canvas', type: 'number', min: 8, max: 80, step: 2, control: 'slider',
    labelKey: 'settings.canvas.connectionRadius', descriptionKey: 'settings.canvas.connectionRadiusDescription',
    aliases: ['connection', 'snap', 'radius', 'grab', 'port', 'area'],
  }),
  defineRow({
    key: 'bionodulo.canvas.edgeReconnectable', section: 'canvas', type: 'boolean',
    labelKey: 'settings.canvas.edgeReconnectable', descriptionKey: 'settings.canvas.edgeReconnectableDescription',
    aliases: ['reconnect', 'drag', 'connection', 'edge', 'endpoint', 'detach', 'delete'],
  }),
  defineRow({
    key: 'bionodulo.canvas.nodeShape', section: 'canvas', type: 'select',
    options: [
      { value: 'round', labelKey: 'settings.canvas.nodeShapeRound' },
      { value: 'box', labelKey: 'settings.canvas.nodeShapeBox' },
      { value: 'card', labelKey: 'settings.canvas.nodeShapeCard' },
    ],
    labelKey: 'settings.canvas.nodeShape', descriptionKey: 'settings.canvas.nodeShapeDescription',
    aliases: ['node', 'shape', 'rounded', 'box', 'card', 'corners'],
  }),
  defineRow({
    key: 'bionodulo.canvas.nodeRadius', section: 'canvas', type: 'number', min: 0, max: 24, step: 1, control: 'slider',
    labelKey: 'settings.canvas.nodeRadius', descriptionKey: 'settings.canvas.nodeRadiusDescription',
    aliases: ['corner', 'radius', 'rounded', 'node'],
  }),
  defineRow({
    key: 'bionodulo.canvas.nodeShadow', section: 'canvas', type: 'boolean',
    labelKey: 'settings.canvas.nodeShadow', descriptionKey: 'settings.canvas.nodeShadowDescription',
    aliases: ['node', 'shadow', 'depth', 'flat'],
  }),
  defineRow({
    key: 'bionodulo.canvas.backgroundPattern', section: 'canvas', type: 'select',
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
  defineRow({
    key: 'bionodulo.canvas.showControls', section: 'canvas', type: 'boolean',
    labelKey: 'settings.canvas.showControls', descriptionKey: 'settings.canvas.showControlsDescription',
    aliases: ['controls', 'zoom', 'buttons', 'toolbar'],
  }),
  defineRow({
    key: 'bionodulo.canvas.nodeFontSize', section: 'canvas', type: 'number', min: 9, max: 18, step: 1, control: 'slider',
    labelKey: 'settings.canvas.nodeFontSize', descriptionKey: 'settings.canvas.nodeFontSizeDescription',
    aliases: ['font', 'size', 'text', 'node', 'label'],
  }),
  defineRow({
    key: 'bionodulo.canvas.paramDensity', section: 'canvas', type: 'select',
    options: [
      { value: 'compact', labelKey: 'settings.canvas.paramDensityCompact' },
      { value: 'all', labelKey: 'settings.canvas.paramDensityAll' },
    ],
    labelKey: 'settings.canvas.paramDensity', descriptionKey: 'settings.canvas.paramDensityDescription',
    aliases: ['parameters', 'fields', 'widgets', 'advanced', 'more', 'optional', 'node'],
  }),
  defineRow({
    key: 'bionodulo.inspector.openOnSelection', section: 'canvas', type: 'boolean',
    labelKey: 'settings.canvas.inspectorOnSelection', descriptionKey: 'settings.canvas.inspectorOnSelectionDescription',
    aliases: ['inspector', 'properties', 'parameters', 'panel', 'select', 'selection', 'open'],
  }),
  defineRow({
    key: 'bionodulo.canvas.panOnScroll', section: 'canvas', type: 'boolean',
    labelKey: 'settings.canvas.panOnScroll', descriptionKey: 'settings.canvas.panOnScrollDescription',
    aliases: ['scroll', 'pan', 'zoom', 'wheel', 'mouse'],
  }),

  // Collaboration
  defineRow({
    key: 'collaboration.mode', section: 'collaboration', type: 'custom', row: 'collabMode',
    labelKey: 'settings.collaboration.mode', descriptionKey: 'settings.collaboration.modeDescription',
    aliases: ['yjs', 'collab', 'share', 'multi-user', 'offline'],
  }),
  defineRow({
    key: 'collaboration.create', section: 'collaboration', type: 'custom', row: 'collabCreate',
    labelKey: 'settings.collaboration.createLink', descriptionKey: 'settings.collaboration.createLinkDescription',
    aliases: ['server', 'create', 'host', 'link', 'invite'],
  }),
  defineRow({
    key: 'collaboration.join', section: 'collaboration', type: 'custom', row: 'collabJoin',
    labelKey: 'settings.collaboration.joinLink', descriptionKey: 'settings.collaboration.joinLinkDescription',
    aliases: ['server', 'join', 'link', 'invite'],
  }),
  defineRow({
    key: 'collaboration.currentLink', section: 'collaboration', type: 'custom', row: 'collabCurrentLink',
    labelKey: 'settings.collaboration.currentLink', descriptionKey: 'settings.collaboration.currentLinkDescription',
    aliases: ['server', 'share', 'copy', 'link'],
    when: ctx => ctx.collabActive && ctx.hasShareLink,
  }),
  defineRow({
    key: 'collaboration.stop', section: 'collaboration', type: 'custom', row: 'collabStop',
    labelKey: 'settings.collaboration.stopCollaboration', descriptionKey: 'settings.collaboration.stopCollaborationDescription',
    aliases: ['server', 'stop', 'leave', 'disconnect', 'offline'],
    when: ctx => ctx.collabActive,
  }),

  // Cache: the result cache lives on the local host, like the cache commands.
  defineRow({
    key: 'bionodulo.cacheEnabled', section: 'cache', type: 'boolean',
    labelKey: 'settings.cache.enableCache', descriptionKey: 'settings.cache.enableCacheDescription',
    aliases: ['cache', 'memoize'],
    when: hostOnly,
  }),
  defineRow({
    key: 'cache.clear', section: 'cache', type: 'custom', row: 'cacheClear',
    labelKey: 'settings.clearCache', descriptionKey: 'settings.cache.clearCacheDescription',
    aliases: ['delete', 'clear', 'purge', 'cache'],
    when: hostOnly,
  }),

  // Execution: the desktop app's local execution, then what the local engine
  // reads, except the last two, which the editor reads when a run starts.
  defineRow({
    key: 'desktop.localExecution', section: 'execution', type: 'custom', row: 'localExecution',
    labelKey: 'settings.execution.localExecution', descriptionKey: 'settings.execution.localExecutionDescription',
    aliases: ['local', 'wsl', 'linux', 'desktop', 'setup', 'engine', 'computer'],
    when: ctx => ctx.desktop,
  }),
  defineRow({
    key: 'bionodulo.execution.maxWorkers', section: 'execution', type: 'number', min: 1, max: 64,
    labelKey: 'settings.execution.maxWorkers', descriptionKey: 'settings.execution.maxWorkersDescription',
    aliases: ['parallel', 'workers', 'concurrency', 'nodes'],
    when: hostOnly,
  }),
  defineRow({
    key: 'bionodulo.execution.maxConcurrentRuns', section: 'execution', type: 'number', min: 1, max: 8,
    labelKey: 'settings.execution.maxConcurrentRuns', descriptionKey: 'settings.execution.maxConcurrentRunsDescription',
    aliases: ['parallel', 'concurrency', 'runs', 'queue'],
    when: hostOnly,
  }),
  defineRow({
    key: 'bionodulo.execution.contentHashing', section: 'execution', type: 'select',
    options: [
      { value: 'fast', labelKey: 'settings.execution.contentHashingFast' },
      { value: 'strong', labelKey: 'settings.execution.contentHashingStrong' },
      { value: 'off', labelKey: 'settings.execution.contentHashingOff' },
    ],
    labelKey: 'settings.execution.contentHashing', descriptionKey: 'settings.execution.contentHashingDescription',
    aliases: ['hash', 'cache', 'key', 'content', 'fingerprint'],
    when: hostOnly,
  }),
  defineRow({
    key: 'bionodulo.execution.envIsolation', section: 'execution', type: 'select',
    options: [
      { value: 'auto', labelKey: 'settings.execution.envIsolationAuto' },
      { value: 'always', labelKey: 'settings.execution.envIsolationAlways' },
      { value: 'off', labelKey: 'settings.execution.envIsolationOff' },
    ],
    labelKey: 'settings.execution.envIsolation', descriptionKey: 'settings.execution.envIsolationDescription',
    aliases: ['environment', 'isolation', 'conda', 'pixi', 'container'],
    when: hostOnly,
  }),
  defineRow({
    key: 'bionodulo.execution.timeoutSeconds', section: 'execution', type: 'number', min: 1,
    labelKey: 'settings.execution.timeoutSeconds', descriptionKey: 'settings.execution.timeoutSecondsDescription',
    aliases: ['timeout', 'seconds', 'limit'],
    when: hostOnly,
  }),
  defineRow({
    key: 'bionodulo.queueHistorySize', section: 'execution', type: 'number', min: 1,
    labelKey: 'settings.execution.queueHistorySize', descriptionKey: 'settings.execution.queueHistorySizeDescription',
    aliases: ['queue', 'history'],
    when: hostOnly,
  }),
  defineRow({
    key: 'bionodulo.execution.runRetention', section: 'execution', type: 'number', min: 0,
    labelKey: 'settings.execution.runRetention', descriptionKey: 'settings.execution.runRetentionDescription',
    aliases: ['history', 'logs', 'keep', 'delete', 'prune', 'disk'],
    when: hostOnly,
  }),
  defineRow({
    key: 'bionodulo.runs.openOnRun', section: 'execution', type: 'boolean',
    labelKey: 'settings.execution.openRunsOnRun', descriptionKey: 'settings.execution.openRunsOnRunDescription',
    aliases: ['runs', 'queue', 'history', 'drawer', 'panel', 'open', 'start'],
  }),
  defineRow({
    key: 'bionodulo.dependencies.installOnRun', section: 'execution', type: 'boolean',
    labelKey: 'settings.execution.installOnRun', descriptionKey: 'settings.execution.installOnRunDescription',
    aliases: ['dependencies', 'install', 'prompt', 'tools', 'deps', 'missing'],
    when: hostOnly,
  }),

  // Files
  defineRow({
    key: 'bionodulo.showHiddenFiles', section: 'files', type: 'boolean',
    labelKey: 'settings.files.showHiddenFiles', descriptionKey: 'settings.files.showHiddenFilesDescription',
    aliases: ['dotfiles', 'hidden'],
  }),

  // AI assistant: the local backend's provider. The cloud editor uses the hosted AI.
  defineRow({
    key: 'bionodulo.llm.provider', section: 'ai', type: 'select',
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
  defineRow({
    key: 'bionodulo.llm.model', section: 'ai', type: 'string',
    labelKey: 'settings.ai.model', descriptionKey: 'settings.ai.modelDescription',
    aliases: ['model', 'gpt', 'claude', 'gemini', 'groq', 'mistral', 'ollama', 'openrouter', 'litellm'],
    when: hostOnly,
  }),
  defineRow({
    key: 'bionodulo.llm.baseUrl', section: 'ai', type: 'string',
    placeholderKey: 'settings.ai.baseUrlPlaceholder',
    labelKey: 'settings.ai.baseUrl', descriptionKey: 'settings.ai.baseUrlDescription',
    aliases: ['endpoint', 'url', 'proxy', 'litellm', 'openai', 'compatible', 'base'],
    when: hostOnly,
  }),
  defineRow({
    key: 'bionodulo.llm.apiKey', section: 'ai', type: 'secret',
    placeholderKey: 'settings.ai.apiKeyPlaceholder',
    labelKey: 'settings.ai.apiKey', descriptionKey: 'settings.ai.apiKeyDescription',
    aliases: ['secret', 'token', 'api', 'key'],
    when: hostOnly,
  }),
  defineRow({
    key: 'bionodulo.llm.temperature', section: 'ai', type: 'number', min: 0, max: 2, step: 0.1,
    labelKey: 'settings.ai.temperature', descriptionKey: 'settings.ai.temperatureDescription',
    aliases: ['temperature', 'creativity'],
    when: hostOnly,
  }),
  defineRow({
    key: 'bionodulo.llm.maxTokens', section: 'ai', type: 'number', min: 256, max: 32768, step: 256,
    labelKey: 'settings.ai.maxTokens', descriptionKey: 'settings.ai.maxTokensDescription',
    aliases: ['max', 'tokens', 'context', 'output', 'limit'],
    when: hostOnly,
  }),
  defineRow({
    key: 'bionodulo.ai.allowCodeTools', section: 'ai', type: 'boolean',
    labelKey: 'settings.ai.allowCodeTools', descriptionKey: 'settings.ai.allowCodeToolsDescription',
    aliases: ['code', 'custom', 'nodes', 'skills', 'tools', 'feynman', 'safety'],
    when: hostOnly,
  }),

  // Telemetry: a local ring buffer with its own storage.
  defineRow({
    key: 'telemetry.record', section: 'telemetry', type: 'custom', row: 'telemetryRecord',
    labelKey: 'settings.telemetryPanel.recordDiagnosticEvents',
    descriptionKey: 'settings.telemetryPanel.recordDiagnosticEventsDescription',
    aliases: ['telemetry', 'diagnostics', 'analytics', 'debug'],
  }),
  defineRow({
    key: 'telemetry.buffer', section: 'telemetry', type: 'custom', row: 'telemetryBuffer',
    labelKey: 'settings.telemetryPanel.buffer',
    aliases: ['telemetry', 'buffer', 'events', 'export'],
  }),
];

/** One row of the table, with its literal key and type. */
export type SettingRow = (typeof SETTING_ROWS)[number];

/** Rows offered in this context, in panel order. */
export function settingRows(ctx: SettingsContext): SettingRow[] {
  return SETTING_ROWS.filter(row => !('when' in row) || row.when(ctx));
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
