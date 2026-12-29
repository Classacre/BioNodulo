// The strings of what a run left on a step: its values, its files and why it
// failed, and "+2 more" below a list. The modules that show them load with the
// first run or on first use and import this file. The run strings of the start-up path are in ../en.ts.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  runFeedback: {
    viewLog: 'View log',
    copy: 'Copy',
    copied: 'Copied',
    copyNamedValue: 'Copy {{name}}',
    copyPath: 'Copy {{path}}',
    openPreview: 'Open preview of {{path}}',
    more_one: '+{{count}} more',
    more_other: '+{{count}} more',
    uncheckedTag: 'not checked',
    uncheckedTitle: 'The editor cannot tell whether this was made before your last change. Run again to be sure.',
  },
});
