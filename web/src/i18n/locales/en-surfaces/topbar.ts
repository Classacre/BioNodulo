// The topbar strings that only surfaces loaded on first use show (a tab's
// menu). The modules that show them import this file, so the strings arrive in
// their chunk, before they first render. The topbar strings of the start-up
// path are in ../en.ts.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  topbar: {
    closeTab: 'Close tab',
    closeOtherTabs: 'Close other tabs',
  },
});
