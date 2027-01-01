// Every sentence about the start of a cloud run. features/runs/runStartup.tsx
// shows them in the console, on the run card and in the run's status message;
// it loads with the first followed run or the Runs panel.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  runStartup: {
    sent: 'Your run was sent to the cloud service.',
    looking: 'Looking for a machine.',
    trying: 'Trying {{place}}.',
    waiting: 'No machine is free right now. Trying again.',
    lost: 'The machine was lost before it began to work. Looking for another one.',
    machine: 'Your machine is ready.',
    machineAt: 'Your machine is ready at {{place}}.',
    anotherMachine: 'Another machine is ready.',
    anotherMachineAt: 'Another machine is ready at {{place}}.',
    newMachine: 'A new machine is ready.',
    newMachineAt: 'A new machine is ready at {{place}}.',
    startedAgo: 'It started {{time}} ago.',
    image: 'Loading the BioNodulo worker onto the machine.',
    imageReady: 'The worker is loaded.',
    imageReadyIn: 'The worker is loaded ({{time}}).',
    guard: 'Checking that your run is sealed off from the machine and its network.',
    worker: 'Starting the worker.',
    started: 'The run has started.',
    startedIn: 'The run has started. The machine took {{time}} to start.',
    goesOn: 'The new machine goes on with the run.',
    summary: 'Start-up {{start}}, work {{work}}',
    summaryWithWait: 'Start-up {{start}}, work {{work}}, waiting {{wait}}',
  },
});
