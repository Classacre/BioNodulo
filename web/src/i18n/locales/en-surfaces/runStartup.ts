// Every sentence about the start of a cloud run. features/runs/runStartup.tsx
// shows them in the console, on the run card and in the run's status message;
// it loads with the first followed run or the Runs panel.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  runStartup: {
    sent: 'Your run was sent to the cloud service.',
    looking: 'Looking for a machine.',
    lookingFree: 'Looking for a machine. This is free.',
    trying: 'Trying {{place}}.',
    waiting: 'No machine is available right now. Trying again.',
    searchFree: 'Looking for a machine is free.',
    lost: 'The machine was lost before it began to work. Looking for another one.',
    lostFree: 'The machine was lost before it began to work, so you pay nothing for it. Looking for another one.',
    machine: 'Your machine is ready.',
    machineAt: 'Your machine is ready at {{place}}.',
    anotherMachine: 'Another machine is ready.',
    anotherMachineAt: 'Another machine is ready at {{place}}.',
    newMachine: 'A new machine is ready.',
    newMachineAt: 'A new machine is ready at {{place}}.',
    startedAgo: 'It started {{time}} ago.',
    startCharged: 'Its start-up is charged from that moment on.',
    startFree: 'Its start-up is free.',
    image: 'Loading the BioNodulo worker onto the machine.',
    imageReady: 'The worker is loaded.',
    imageReadyIn: 'The worker is loaded ({{time}}).',
    guard: 'Checking that your run is sealed off from the machine and its network.',
    worker: 'Starting the worker.',
    started: 'The run has started.',
    goesOn: 'The new machine goes on with the run.',
    tookTime: 'The machine took {{time}} to start.',
    tookCharged: 'The machine took {{time}} to start, which is charged.',
    tookCapped: 'The machine took {{time}} to start, of which 10 minutes are charged.',
    waitFree: 'The wait for it was free.',
    summary: 'Start-up {{start}}, work {{work}}',
    summaryWithWait: 'Start-up {{start}}, work {{work}}, waiting {{wait}}',
  },
});
