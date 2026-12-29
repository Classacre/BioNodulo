// Files as a person has them on the desktop: a workflow, a picture that carries
// one as the image export writes it, and a picture that carries none.
import type { Workflow } from '../../types';
import { embedWorkflowInPng } from '../../utils/pngMetadata';

// One white pixel.
const PIXEL = Uint8Array.from(atob(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8/5+hHgAHggJ/PchI7wAAAABJRU5ErkJggg==',
), character => character.charCodeAt(0));

export function workflowNamed(name: string, nodeCount = 1): Workflow {
  return {
    version: '2.0', app: 'bionodulo', name, description: '', edges: [], outputs: {}, parameters: [],
    nodes: Array.from({ length: nodeCount }, (_, i) => ({ id: `n${i}`, type: 'string_primitive', position: [i * 300, 0], params: { value: name } })),
  };
}

export function plainPng(fileName: string): File {
  return new File([PIXEL], fileName, { type: 'image/png' });
}

export function pngFile(fileName: string, workflow: Workflow): File {
  return new File([new Uint8Array(embedWorkflowInPng(PIXEL, workflow))], fileName, { type: 'image/png' });
}

export function jsonFile(fileName: string, value: unknown): File {
  return new File([JSON.stringify(value)], fileName, { type: 'application/json' });
}
