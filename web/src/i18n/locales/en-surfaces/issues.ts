// The issues strings that only surfaces loaded on first use show. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render. The issues strings of the start-up path
// are in ../en.ts.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  issues: {
    engine: '{{text}}',
    cycle: 'Wired in a circle: {{nodes}}. Remove one of the links between them.',
    address: {
      s3Input: '{{input}} holds an address that begins with {{scheme}}, which this step cannot fetch: it fetches http, https and ftp. Use S3 Download in its place.',
      input: '{{input}} holds an address that begins with {{scheme}}, which this step cannot fetch: it fetches http, https and ftp. Choose a file or give an https address.',
      text: '{{input}} holds an address that begins with {{scheme}}, which this step cannot fetch: it opens files only. Name files it can open.',
      localSource: '{{input}} holds an address that begins with {{scheme}}, which this step reads as a path on the computer: its source is set to a file there. Set the source to a web address, or choose a file.',
      tool: '{{input}} holds an address that begins with {{scheme}}, which most tools cannot open. Put Input File, or the input step for this kind of file, in front of it and link the two.',
      toolS3: '{{input}} holds an address that begins with {{scheme}}, which most tools cannot open. Put S3 Download in front of it and link the two.',
    },
    withdrawn: 'This step was withdrawn and may not run.',
    withdrawnFails: 'This step was withdrawn and always fails. The run will stop here, unless the workflow goes on after a failed step.',
    withdrawnToo: 'This step was withdrawn for the same reason.',
    textForNumber: '{{input}} holds a text where this step takes a number, and the step refuses it. The run will stop here, unless the workflow goes on after a failed step. Enter the number again.',
    noSuchStep: '{{input}} names {{names}}, and there is no such step beside this one, so nothing is tried again for it. Enter the id of the step again, or open the template again.',
    noSuchFolder: '{{input}} names the folder {{names}}, and this workflow has no such group or loop, so no row matches it. Open the template again, or enter the folder again.',
    sections: {
      connection: 'Connections',
      value: 'Values',
      withdrawn: 'Withdrawn steps',
      tools: 'Missing tools',
      host: 'This computer',
      run: 'Last run',
    },
    empty: 'No issues. Ready to run.',
    locateTitle: 'Select {{node}} and bring it into view',
    viewLog: 'View log',
    copy: 'Copy',
    installing: 'Installing...',
    neededBy: 'Needed by {{nodes}}',
    inSubgraph: 'In {{path}}',
    refused: {
      missing: 'Not available for this Mac: {{tools}}.',
      together: 'These cannot be installed together on this Mac: {{tools}}.',
      without: 'Run the workflow on the cloud, or take out the steps that need them.',
      separate: 'Run the workflow on the cloud, or put the steps that need them into separate workflows.',
    },
    host: {
      optional: 'Optional, not found: {{tools}}',
    },
    run: {
      stale: 'Edited since this run',
    },
    gate: {
      fixToRun_one: 'Fix {{count}} issue before running',
      fixToRun_other: 'Fix {{count}} issues before running',
      sheetRows_one: 'Fix {{count}} row of the sheet before running',
      sheetRows_other: 'Fix {{count}} rows of the sheet before running',
      sheetCell: 'Row {{row}} ({{name}}): column "{{column}}" is empty, and {{node}} needs it',
      sheetRow: 'Row {{row}} ({{name}}): {{node}}: {{problem}}',
      sheetWrong: 'Row {{row}} ({{name}}): column "{{column}}" holds "{{text}}". {{reason}}',
      sheetEmpty: 'Row {{row}} ({{name}}): column "{{column}}" is empty. {{reason}}',
      more_one: 'and {{count}} more',
      more_other: 'and {{count}} more',
    },
    missingTools: {
      title_one: 'This workflow needs {{count}} tool that is not installed',
      title_other: 'This workflow needs {{count}} tools that are not installed',
      titleEnvironment: "This workflow's environment is not installed",
      titleNotReady: "This workflow's environment is not ready to run in",
      body_one: 'Install it now and the run starts when it is ready, or run anyway: the steps that need it will fail.',
      body_other: 'Install them now and the run starts when they are ready, or run anyway: the steps that need them will fail.',
      bodyNotInstallable_one: 'It cannot be installed from here; Issues says more about it. Run anyway and the steps that need it will fail.',
      bodyNotInstallable_other: 'They cannot be installed from here; Issues says more about them. Run anyway and the steps that need them will fail.',
      bodyRefused: 'The workflow can run on the cloud. Run it here anyway and the steps that need a missing tool will fail.',
      unproven: 'Not every tool exists for a Mac. The installation says which ones do not, and the workflow can then run on the cloud.',
      installAndRun: 'Install and run',
      runAnyway: 'Run anyway',
    },
    install: {
      environmentRunning: 'Installing the tools of this workflow',
      environmentDone: 'Tools installed',
      environmentLost: 'The install was lost',
      environmentLostMessage: "The app's engine no longer knows this install, for example because it restarted. Press Run or Install environment to start it again.",
      toolRunning: 'Installing {{tool}}',
      toolDone: '{{tool}} installed. Reload the page to use it.',
      toolAlreadyThere: '{{tool}} is already installed',
      showLog: 'Show log',
    },
  },
});
