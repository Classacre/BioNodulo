import { useEffect, useState } from 'react';
import type { ComponentType } from 'react';
import { useTranslation } from 'react-i18next';
import { ApiError, apiPost } from '../api/client';
import { getLocalExecutionStatus, openLocalExecutionSetup, type LocalExecutionStatus } from '../desktop/host';
import { supportedLanguages, type SupportedLanguage } from '../i18n';
import { switchLanguage } from '../i18n/switchLanguage';
import { usePaletteTheme } from '../hooks/usePaletteTheme';
import { addCustomPalette, BUILT_IN_PALETTES, completePalette, customPaletteId, paletteDisplayName, type PaletteMode, type PaletteToken, type PaletteTokens, type ThemePalette } from '../state/palettes';
import { logError } from '../state/logging';
import { toast } from '../state/notifications';
import {
  clearTelemetry,
  exportTelemetryAsText,
  getTelemetryEvents,
  isTelemetryEnabled,
  setTelemetryEnabled,
  subscribeTelemetry,
} from '../state/telemetry';
import { contrastRatio } from '../utils/typeColors';
import { Switch } from '../components/ui/Switch';
import type { CustomRowId, SettingRowDefinition } from './settingRows';
import { SettingRowFrame, settingLabelId } from './SettingControl';
import '../i18n/locales/en-surfaces/settings';

/** Collaboration state and actions the shell lends to the Settings panel. */
export interface CollabRowProps {
  collabEnabled?: boolean;
  collabConnected?: boolean;
  collabConnecting?: boolean;
  collabShareLink?: string;
  hasJoinLink?: boolean;
  onCreateCollabSession?: () => void;
  onJoinCollabSession?: () => void;
  onLeaveCollabSession?: () => void;
}

interface CustomRowProps {
  row: SettingRowDefinition;
  collab: CollabRowProps;
}

function download(name: string, blob: Blob) {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = name;
  link.click();
  URL.revokeObjectURL(link.href);
}

function LanguageRow({ row }: CustomRowProps) {
  const { i18n } = useTranslation();
  return (
    <SettingRowFrame row={row}>
      <select
        className="select-input"
        value={i18n.language?.startsWith('es') ? 'es' : 'en'}
        onChange={event => void switchLanguage(event.target.value as SupportedLanguage)}
        aria-labelledby={settingLabelId(row.key)}
      >
        {supportedLanguages.map(lang => (
          <option key={lang.code} value={lang.code}>{lang.label}</option>
        ))}
      </select>
    </SettingRowFrame>
  );
}

const isBuiltInPalette = (id: string) => BUILT_IN_PALETTES.some(palette => palette.id === id);

/** A theme file's colours of one mode: a text for each token it names. */
const isTokenSet = (tokens: unknown) => typeof tokens === 'object' && tokens !== null && !Array.isArray(tokens)
  && Object.values(tokens).every(color => typeof color === 'string');

/**
 * The colours that stand for a theme in the list: those it names, else its
 * own accent, canvas and surface, as in a theme made here. A file made by hand
 * can lack them, and so can a theme that was saved from one.
 */
function palettePreview(palette: ThemePalette): string[] {
  const named: unknown = palette.preview;
  if (Array.isArray(named) && named.length > 0 && named.every(color => typeof color === 'string')) return named;
  const { accent, canvas, surface } = completePalette(palette)[palette.mode === 'dark' ? 'dark' : 'light'];
  return [accent, canvas, surface];
}

function PaletteRow({ row }: CustomRowProps) {
  const { t } = useTranslation();
  const { paletteId, palettes, setPalette, resetPalette } = usePaletteTheme();

  const exportPalette = () => {
    const palette = palettes.find(item => item.id === paletteId);
    if (!palette) return;
    const name = `${palette.id}.palette.json`;
    // The file names the theme it is a copy of, so that it keeps that theme's
    // own rules when a person gives it another id.
    const file = isBuiltInPalette(palette.id) ? { ...palette, base: palette.id } : palette;
    download(name, new Blob([JSON.stringify(file, null, 2)], { type: 'application/json' }));
    toast.success(t('settings.appearance.paletteExported'), { message: name });
  };

  const importPalette = async (file: File) => {
    try {
      let palette = JSON.parse(await file.text()) as ThemePalette;
      if (!palette?.id || !palette.name || typeof palette.id !== 'string' || typeof palette.name !== 'string'
        || !isTokenSet(palette.light) || !isTokenSet(palette.dark)) throw new Error(t('settings.appearance.invalidPaletteFile'));
      palette = { ...palette, preview: palettePreview(palette) };
      // Under the id of a built-in theme that theme would be shown in its place.
      if (isBuiltInPalette(palette.id)) palette = { ...palette, base: palette.id, id: `${palette.id}-copy` };
      addCustomPalette(palette);
      setPalette(palette.id);
      toast.success(t('settings.appearance.paletteImported'), { message: palette.name });
    } catch (err) {
      logError('settings.palette.import', err);
      toast.error(t('settings.appearance.paletteImportFailed'), { message: err instanceof Error ? err.message : String(err) });
    }
  };

  const paletteDescription = (palette: ThemePalette) => palette.descriptionKey
    ? t(palette.descriptionKey, { defaultValue: palette.description })
    : palette.description;

  return (
    <>
      <SettingRowFrame row={row}>
        <button className="btn btn-sm" onClick={resetPalette} type="button">{t('common.reset')}</button>
      </SettingRowFrame>
      <div className="palette-actions">
        <button className="btn btn-sm" onClick={exportPalette} type="button">{t('settings.appearance.exportPalette')}</button>
        <label className="btn btn-sm">
          {t('settings.appearance.importPalette')}
          <input accept=".json,application/json" onChange={event => event.target.files?.[0] && void importPalette(event.target.files[0])} type="file" />
        </label>
      </div>
      <div className="palette-preview-list">
        {palettes.map(palette => (
          <button
            className={`palette-preview-card ${paletteId === palette.id ? 'active' : ''}`}
            key={palette.id}
            onClick={() => setPalette(palette.id)}
            title={paletteDescription(palette)}
            type="button"
          >
            <span>{paletteDisplayName(palette, t)}</span>
            <span className="palette-swatches">
              {palettePreview(palette).map((color, index) => <i key={index} style={{ background: color }} />)}
            </span>
          </button>
        ))}
      </div>
    </>
  );
}

const PALETTE_MAKER_FIELDS = [
  { key: 'canvas', labelKey: 'settings.appearance.makerCanvas' },
  { key: 'surface', labelKey: 'settings.appearance.makerSurface' },
  { key: 'text', labelKey: 'settings.appearance.makerText' },
  { key: 'accent', labelKey: 'settings.appearance.makerAccent' },
  { key: 'border', labelKey: 'settings.appearance.makerBorder' },
  { key: 'danger', labelKey: 'settings.appearance.makerDanger' },
  { key: 'warning', labelKey: 'settings.appearance.makerWarning' },
  { key: 'success', labelKey: 'settings.appearance.makerSuccess' },
  { key: 'info', labelKey: 'settings.appearance.makerInfo' },
] as const satisfies ReadonlyArray<{ key: PaletteToken; labelKey: string }>;

type PaletteMakerKey = typeof PALETTE_MAKER_FIELDS[number]['key'];

const DEFAULT_MAKER_COLORS: Record<PaletteMakerKey, string> = {
  canvas: '#eef3f4',
  surface: '#ffffff',
  text: '#1d2930',
  accent: '#0d9488',
  border: '#d9e1e5',
  danger: '#dc2626',
  warning: '#f59e0b',
  success: '#16a34a',
  info: '#2563eb',
};

function PaletteMakerRow({ row }: CustomRowProps) {
  const { t } = useTranslation();
  const { setPalette } = usePaletteTheme();
  const [name, setName] = useState('');
  const [mode, setMode] = useState<PaletteMode>('light');
  const [colors, setColors] = useState<Record<PaletteMakerKey, string>>(DEFAULT_MAKER_COLORS);

  const save = () => {
    const paletteName = name.trim() || t('settings.appearance.makerDefaultName');
    const id = customPaletteId(name);
    const baseTokens: PaletteTokens = { ...colors };
    const completed = completePalette({
      id,
      name: paletteName,
      description: t('settings.appearance.makerDescription'),
      preview: [colors.accent, colors.canvas, colors.surface],
      light: mode === 'light' ? baseTokens : {},
      dark: mode === 'dark' ? baseTokens : {},
    });
    addCustomPalette({
      id,
      name: paletteName,
      description: t('settings.appearance.makerDescription'),
      preview: completed.preview,
      light: mode === 'light' ? baseTokens : completed.light,
      dark: mode === 'dark' ? baseTokens : completed.dark,
      canvasPattern: 'dots',
      mode,
    });
    setPalette(id);
    toast.success(t('settings.appearance.makerSaved'), { message: paletteName });
  };

  return (
    <SettingRowFrame row={row}>
      <div className="palette-maker">
        <input
          className="text-input palette-maker-name"
          value={name}
          onChange={event => setName(event.target.value)}
          aria-label={t('settings.appearance.makerName')}
          placeholder={t('settings.appearance.makerName')}
        />
        <select
          className="select-input"
          value={mode}
          onChange={event => setMode(event.target.value as PaletteMode)}
          aria-label={t('settings.appearance.makerMode')}
        >
          <option value="light">{t('settings.appearance.themeLight')}</option>
          <option value="dark">{t('settings.appearance.themeDark')}</option>
        </select>
        <button className="btn btn-sm" type="button" onClick={save}>{t('settings.appearance.makerSave')}</button>
        <div className="palette-maker-colors">
          {PALETTE_MAKER_FIELDS.map(field => (
            <label key={field.key} className="palette-maker-color">
              <span>{t(field.labelKey)}</span>
              <input
                type="color"
                value={colors[field.key]}
                onChange={event => setColors(prev => ({ ...prev, [field.key]: event.target.value }))}
                aria-label={t(field.labelKey)}
              />
            </label>
          ))}
        </div>
        {/* Always there: a live region is read out when its text changes, not when it appears. */}
        <div className="palette-maker-status" role="status">
          {contrastRatio(colors.accent, colors.surface) < 3 && (
            <p className="palette-maker-warning">{t('settings.appearance.makerAccentFaint')}</p>
          )}
        </div>
      </div>
    </SettingRowFrame>
  );
}

function CollabModeRow({ row, collab }: CustomRowProps) {
  const { t } = useTranslation();
  const status = collab.collabEnabled
    ? collab.collabConnected ? 'statusLive' : collab.collabConnecting ? 'statusConnecting' : 'statusEnabled'
    : collab.hasJoinLink ? 'statusLinkReady' : 'statusOffline';
  return (
    <SettingRowFrame row={row}>
      <span className={`collab-mode-pill ${collab.collabEnabled ? 'online' : 'offline'}`}>
        {t(`settings.collaboration.${status}`)}
      </span>
    </SettingRowFrame>
  );
}

function CollabCreateRow({ row, collab }: CustomRowProps) {
  const { t } = useTranslation();
  return (
    <SettingRowFrame row={row}>
      <button className="btn btn-primary btn-sm" type="button" onClick={collab.onCreateCollabSession} disabled={!collab.onCreateCollabSession}>
        {t('common.create')}
      </button>
    </SettingRowFrame>
  );
}

function CollabJoinRow({ row, collab }: CustomRowProps) {
  const { t } = useTranslation();
  return (
    <SettingRowFrame row={row}>
      <button className="btn btn-sm" type="button" onClick={collab.onJoinCollabSession} disabled={!collab.onJoinCollabSession}>
        {t('settings.collaboration.joinAction')}
      </button>
    </SettingRowFrame>
  );
}

function CollabCurrentLinkRow({ row, collab }: CustomRowProps) {
  return (
    <SettingRowFrame row={row}>
      <div className="collab-settings-link" title={collab.collabShareLink}>{collab.collabShareLink}</div>
    </SettingRowFrame>
  );
}

function CollabStopRow({ row, collab }: CustomRowProps) {
  const { t } = useTranslation();
  return (
    <SettingRowFrame row={row}>
      <button className="btn btn-sm" type="button" onClick={collab.onLeaveCollabSession} disabled={!collab.onLeaveCollabSession}>
        {t('settings.collaboration.stopAction')}
      </button>
    </SettingRowFrame>
  );
}

function CacheClearRow({ row }: CustomRowProps) {
  const { t } = useTranslation();
  const clear = async () => {
    try {
      const data = await apiPost<{ entries_deleted?: number }>('/cache/clear');
      toast.success(t('settings.cache.clearedTitle'), { message: t('settings.cache.entriesDeleted', { count: data?.entries_deleted || 0 }) });
    } catch (err) {
      logError('settings.cache.clear', err);
      toast.error(t('settings.cache.clearFailed'), {
        message: err instanceof ApiError ? undefined : t('settings.cache.serverUnreachable'),
      });
    }
  };
  return (
    <SettingRowFrame row={row}>
      <button className="btn btn-secondary btn-sm" type="button" onClick={() => void clear()}>{t('common.clear')}</button>
    </SettingRowFrame>
  );
}

const LOCAL_EXECUTION_STATE_KEYS: Record<Exclude<LocalExecutionStatus['state'], 'ready'>, string> = {
  'wsl-missing': 'settings.localExecution.wslMissing',
  'wsl-not-answering': 'settings.localExecution.notAnswering',
  'reboot-required': 'settings.localExecution.rebootRequired',
  'distro-missing': 'settings.localExecution.distroMissing',
  'wsl-v1': 'settings.localExecution.wslV1',
  'engine-missing': 'settings.localExecution.engineMissing',
};

function localExecutionLabelKey(status: LocalExecutionStatus): string {
  if (status.state !== 'ready') return LOCAL_EXECUTION_STATE_KEYS[status.state] ?? 'settings.localExecution.off';
  return status.enabled || !status.requiresWsl ? 'settings.localExecution.on' : 'settings.localExecution.off';
}

/**
 * The desktop app's local execution. Only Windows has a setup (a private WSL2
 * distribution); the shell's own page does it, after asking natively, while
 * the editor is closed.
 */
function LocalExecutionRow({ row }: CustomRowProps) {
  const { t } = useTranslation();
  const [status, setStatus] = useState<LocalExecutionStatus | 'checking' | 'unavailable'>('checking');
  useEffect(() => {
    let live = true;
    getLocalExecutionStatus()
      .then(next => { if (live) setStatus(next); })
      .catch(() => { if (live) setStatus('unavailable'); });
    return () => { live = false; };
  }, []);

  const openSetup = () => {
    // false: the person cancelled in the shell's dialog; true: the editor closes.
    openLocalExecutionSetup().catch((err: unknown) => {
      toast.error(t('settings.localExecution.openSetupFailed'), { message: err instanceof Error ? err.message : String(err) });
    });
  };

  if (status === 'checking' || status === 'unavailable') {
    return (
      <SettingRowFrame row={row} description={status === 'unavailable' ? t('settings.localExecution.unavailable') : undefined}>
        {status === 'checking' && <span className="collab-mode-pill">{t('settings.localExecution.checking')}</span>}
      </SettingRowFrame>
    );
  }
  const labelKey = localExecutionLabelKey(status);
  return (
    <SettingRowFrame row={row} description={status.requiresWsl ? undefined : t('settings.localExecution.native')}>
      <span className={`collab-mode-pill${labelKey === 'settings.localExecution.on' ? ' online' : ''}`}>{t(labelKey)}</span>
      {status.requiresWsl && (
        <button className="btn btn-sm" type="button" onClick={openSetup}>{t('settings.localExecution.openSetup')}</button>
      )}
    </SettingRowFrame>
  );
}

function TelemetryRecordRow({ row }: CustomRowProps) {
  const [enabled, setEnabled] = useState(() => isTelemetryEnabled());
  return (
    <SettingRowFrame row={row}>
      <Switch
        checked={enabled}
        onChange={next => {
          setEnabled(next);
          setTelemetryEnabled(next);
        }}
        labelledBy={settingLabelId(row.key)}
      />
    </SettingRowFrame>
  );
}

const TELEMETRY_BUFFER_LIMIT = 200;

function TelemetryBufferRow({ row }: CustomRowProps) {
  const { t } = useTranslation();
  const [eventCount, setEventCount] = useState(() => getTelemetryEvents().length);
  useEffect(() => subscribeTelemetry(events => setEventCount(events.length)), []);

  const exportEvents = () => {
    const text = exportTelemetryAsText();
    if (!text) {
      toast.info(t('settings.telemetryPanel.noEventsToast'));
      return;
    }
    const name = `bionodulo-telemetry-${Date.now()}.log`;
    download(name, new Blob([text], { type: 'text/plain' }));
    toast.success(t('settings.telemetryPanel.exportedToast'), { message: name });
  };

  const description = t(
    eventCount === 1 ? 'settings.telemetryPanel.bufferDescription' : 'settings.telemetryPanel.bufferDescriptionPlural',
    { count: eventCount, limit: TELEMETRY_BUFFER_LIMIT },
  );
  return (
    <SettingRowFrame row={row} description={description}>
      <button type="button" className="btn btn-sm" onClick={exportEvents} disabled={eventCount === 0}>{t('common.export')}</button>
      <button type="button" className="btn btn-sm btn-ghost" onClick={() => clearTelemetry()} disabled={eventCount === 0}>{t('common.clear')}</button>
    </SettingRowFrame>
  );
}

export const CUSTOM_ROWS: Record<CustomRowId, ComponentType<CustomRowProps>> = {
  language: LanguageRow,
  palette: PaletteRow,
  paletteMaker: PaletteMakerRow,
  collabMode: CollabModeRow,
  collabCreate: CollabCreateRow,
  collabJoin: CollabJoinRow,
  collabCurrentLink: CollabCurrentLinkRow,
  collabStop: CollabStopRow,
  cacheClear: CacheClearRow,
  localExecution: LocalExecutionRow,
  telemetryRecord: TelemetryRecordRow,
  telemetryBuffer: TelemetryBufferRow,
};
