// The strings of a run the engine refused. The module that shows them
// (features/runs/runRefusal) is loaded when that first happens, and imports
// this file, so the strings arrive with it.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  runRefusal: {
    contract: "'{{to}}' needs {{what}} {{needs}}, and '{{from}}' gives {{gets}}",
  },
});
