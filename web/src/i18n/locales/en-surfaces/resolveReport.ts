// The resolveReport strings that only surfaces loaded on first use show. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render. The resolveReport strings of the start-up path
// are in ../en.ts.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  resolveReport: {
    installMessages: {
      resolvedPackages: 'Resolved {{count}} packages for env {{env}}',
      generatingManifest: 'Generating pixi.toml manifest...',
      lockingDependencies: 'Locking dependencies with pixi (this may take a moment)...',
      fetchingPixi: 'Fetching pixi, the program that installs the tools...',
      findingRefusedTools: 'Finding out which tools are not available for this Mac...',
      installingPackages: 'Installing packages into environment...',
      environmentReady: 'Environment {{env}} ready with {{count}} packages',
      installationCancelled: 'Installation cancelled',
    },
  },
});
