import { CURATED_TEMPLATE_INPUTS } from './generated/curatedTemplateInputs';
import type { TemplateInfo, Workflow } from './types';
import { notifyCodeLoadFailure } from './utils/codeLoadNotice';
import type { LocalInputArtifact } from './utils/workflowFiles';

// The templates bundled with the editor are asked for only when the host cannot
// list or serve its own, so the code that lists them is loaded then too.
const bundled = () => import('./bundledTemplates').catch(error => {
  notifyCodeLoadFailure(error);
  throw error;
});

export async function listLocalTemplates(): Promise<TemplateInfo[]> {
  return (await bundled()).listLocalTemplates();
}

export async function getLocalTemplateWorkflow(filename: string): Promise<Workflow | null> {
  return (await bundled()).getLocalTemplateWorkflow(filename);
}

// These inputs are supplied by the worker's packaged template fixtures or its
// public example-data manifest. Trust exact paths from shipped definitions,
// never a caller's prefix alone: arbitrary local paths still require uploads.
const curatedInputArtifacts = new Set(CURATED_TEMPLATE_INPUTS);

export function isCuratedTemplateInputArtifact(artifact: LocalInputArtifact): boolean {
  return curatedInputArtifacts.has(`${artifact.kind}:${artifact.path}`);
}
