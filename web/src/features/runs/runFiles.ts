// The files a run left, step by step, as the run's detail lists them: what each
// step gave on its outputs under its own name, and a report or plot a step
// shows that is none of its outputs. The pages the engine makes of the start of
// a file are left out: they show a file that is listed already.

import { classifyOutput, outputText, previewForOutput, samePath } from '../runFeedback/runResults';
import type { RunRecord } from '../../types';
import { isHeadPage } from '../../utils/nodePreview';

export interface RunFile {
  path: string;
  /** What the step shows of this file, if it does. */
  preview: string | null;
}

export interface StepFiles {
  nodeId: string;
  files: RunFile[];
}

export function runFiles(
  { node_outputs: outputs, previews, artifacts }: Pick<RunRecord, 'node_outputs' | 'previews' | 'artifacts'>,
  order: readonly string[],
): StepFiles[] {
  const nodeIds = new Set([...order, ...Object.keys(outputs ?? {}), ...Object.keys(previews ?? {}), ...Object.keys(artifacts ?? {})]);
  const steps: StepFiles[] = [];
  for (const nodeId of nodeIds) {
    const preview = previews?.[nodeId] ?? null;
    const given = Object.values(outputs?.[nodeId] ?? {}).filter(value => classifyOutput(value) === 'path').map(outputText);
    const paths: string[] = [];
    for (const path of [...given, artifacts?.[nodeId], preview && !isHeadPage(preview) ? preview : null]) {
      if (path && !paths.some(other => samePath(other, path))) paths.push(path);
    }
    if (paths.length > 0) steps.push({ nodeId, files: paths.map(path => ({ path, preview: previewForOutput(path, preview, paths) })) });
  }
  return steps;
}
