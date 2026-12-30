// The strings of a run in the cloud that the desktop app starts: the question
// before it, its upload, and where the run is found later. The modules that
// show them load with the first such run and import this file, so the strings
// arrive with them.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  cloudRunQuestion: {
    title: "Run '{{name}}' on BioNodulo Cloud?",
    file: '{{path}} ({{size}})',
    andMore: '{{files}} and {{count}} more',
    files_one: "This file is uploaded to your team's cloud files: {{files}}.",
    files_other: "These files are uploaded to your team's cloud files: {{files}}. {{size}} in all.",
    machine: 'Machine: {{machine}}, {{each}} credits per hour.',
    stored: 'The workflow is stored in your cloud account.',
    storedWithPaths: 'The workflow is stored in your cloud account, with the paths of these files as they stand in its steps.',
    password_one: 'It holds a password ({{places}}), which is sent with it.',
    password_other: 'It holds passwords ({{places}}), which are sent with it.',
    storedKey_one: '{{places}} names a key that is stored on this computer. The cloud does not have it, so a step that needs it stops.',
    storedKey_other: 'These fields name keys that are stored on this computer: {{places}}. The cloud does not have them, so a step that needs one stops.',
    place: '{{step}}: {{field}}',
    uploadAndRun: 'Upload and run',
    run: 'Run',
    stoppedTitle: 'Stopped. No run was started.',
    stoppedMessage: '{{name}} was already on its way and still arrives in your cloud files.',
    whereFound: 'If you restart the app, you find this run in the cloud editor: its History panel lists the latest ones. You open the cloud editor from your cloud account.',
    openAccount: 'Open cloud account',
    accountChanged: 'You signed out or changed the account in the meantime. No run was started. Press Run on cloud again.',
  },
});
