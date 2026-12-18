// The settings strings that only surfaces loaded on first use show. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render. The settings strings of the start-up path
// are in ../en.ts.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  settings: {
    title: 'Settings',
    languageSwitchFailed: 'Could not switch the language',
    sectionsNav: 'Settings sections',
    searchPlaceholder: 'Search settings... (e.g. theme, cache)',
    searchAria: 'Search settings',
    searchNoMatch: 'No settings match "{{query}}"',
    searchMatchCount_one: '{{count}} match',
    searchMatchCount_other: '{{count}} matches',
    appearance: {
      themeLight: 'Light',
      themeDark: 'Dark',
      exportPalette: 'Export theme',
      importPalette: 'Import theme',
      makerName: 'Theme name',
      makerDefaultName: 'Custom theme',
      makerMode: 'Base mode',
      makerSave: 'Save theme',
      makerSaved: 'Theme saved',
      makerCanvas: 'Canvas',
      makerSurface: 'Surface',
      makerText: 'Text',
      makerAccent: 'Accent',
      makerBorder: 'Border',
      makerDanger: 'Danger',
      makerWarning: 'Warning',
      makerSuccess: 'Success',
      makerInfo: 'Info',
      paletteExported: 'Theme exported',
      paletteImported: 'Theme imported',
      paletteImportFailed: 'Could not import theme',
      invalidPaletteFile: 'Invalid theme file',
    },
    collaboration: {
      statusLive: 'Live',
      statusConnecting: 'Connecting',
      statusEnabled: 'Enabled',
      statusLinkReady: 'Link ready',
      statusOffline: 'Offline',
      joinAction: 'Join',
      stopAction: 'Stop',
    },
    cache: {
      serverUnreachable: 'Server unreachable',
    },
    localExecution: {
      native: 'Workflows run directly on this computer.',
      unavailable: 'The desktop app does not answer this window, so local execution cannot be changed from here.',
      checking: 'Checking…',
      on: 'On',
      off: 'Off',
      wslMissing: 'WSL2 needed',
      rebootRequired: 'Restart Windows',
      distroMissing: 'Not set up',
      wslV1: 'WSL 1 only',
      engineMissing: 'Engine missing',
      openSetup: 'Open setup…',
      openSetupFailed: 'Could not open local execution setup',
    },
    secret: {
      saved: 'Saved',
      notSet: 'Not set',
      replacePlaceholder: 'Enter a new key to replace it',
    },
    telemetryPanel: {
      noEventsToast: 'No telemetry events recorded yet',
      exportedToast: 'Telemetry exported',
      bufferDescription: '{{count}} event stored (capped at {{limit}})',
      bufferDescriptionPlural: '{{count}} events stored (capped at {{limit}})',
    },
  },
});
