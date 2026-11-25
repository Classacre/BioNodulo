/// <reference types="vite/client" />

import { CURATED_TEMPLATE_INPUTS } from './generated/curatedTemplateInputs';
import type { TemplateInfo, Workflow } from './types';
import { isDrawingOnly } from './utils/drawingOnly';
import type { LocalInputArtifact } from './utils/workflowFiles';

// The templates bundled with the editor are the fallback for a host that cannot
// list or serve its own, so each one is a chunk of its own, loaded only then.
const loaders = import.meta.glob<Workflow>('../../templates/*.json', { import: 'default' });

async function templateData(load: () => Promise<Workflow>): Promise<Workflow> {
  // The module's object is shared by every importer; callers get their own copy.
  return structuredClone(await load());
}

// Frames (type "group"), notes and reroute dots are not steps of the workflow.
function isStep(node: Workflow['nodes'][number]): boolean {
  return !isDrawingOnly(node);
}

function filenameFromPath(path: string): string {
  return path.split('/').pop() || path;
}

function titleFromStem(stem: string): string {
  return stem.replace(/_/g, ' ').replace(/\b\w/g, char => char.toUpperCase());
}

function deriveCategory(name: string, description: string, tools: string[]): string {
  const text = `${name} ${description} ${tools.join(' ')}`.toLowerCase();
  if (text.includes('single cell') || text.includes('cellranger') || text.includes('10x')) return 'Single Cell';
  if (text.includes('rna') || text.includes('deseq') || text.includes('featurecounts') || text.includes('salmon')) return 'RNA-Seq';
  if (text.includes('variant') || text.includes('vcf') || text.includes('gatk') || text.includes('bcftools')) return 'Variant Calling';
  if (text.includes('assembly') || text.includes('spades') || text.includes('megahit')) return 'Assembly';
  if (text.includes('metagenomics') || text.includes('kraken') || text.includes('humann')) return 'Metagenomics';
  if (text.includes('chip') || text.includes('macs')) return 'ChIP-Seq';
  if (text.includes('phylo') || text.includes('tree') || text.includes('mafft')) return 'Phylogenetics';
  if (text.includes('plot') || text.includes('r ')) return 'Visualization';
  if (text.includes('qc') || text.includes('fastqc') || text.includes('multiqc')) return 'Quality Control';
  return 'Other';
}

function deriveTags(name: string, description: string, tools: string[]): string[] {
  const tags = new Set<string>();
  for (const tool of tools.slice(0, 6)) {
    if (tool) tags.add(tool);
  }
  for (const token of `${name} ${description}`.toLowerCase().match(/[a-z0-9]+/g) || []) {
    if (token.length > 3 && tags.size < 8) tags.add(token);
  }
  return Array.from(tags);
}

function derivePreviewSteps(nodes: Workflow['nodes']): string[] {
  return nodes
    .filter(isStep)
    .slice(0, 5)
    .map(node => node.ui?.title || node.type.replace(/_/g, ' '))
    .filter(Boolean);
}

export async function listLocalTemplates(): Promise<TemplateInfo[]> {
  const templates = await Promise.all(Object.entries(loaders).map(async ([path, load]) => {
    const filename = filenameFromPath(path);
    const stem = filename.replace(/\.json$/i, '');
    const workflow = await templateData(load);
    const nodes = Array.isArray(workflow.nodes) ? workflow.nodes : [];
    const meta = workflow as Workflow & { category?: string; tags?: string[]; tools?: string[] };
    const tools = (meta.tools || Array.from(new Set(nodes.map(node => node.type).filter(Boolean)))).sort();
    const name = workflow.name || titleFromStem(stem);
    const description = workflow.description || '';
    return {
      id: stem,
      name,
      filename,
      description,
      category: meta.category || deriveCategory(name, description, tools),
      tags: meta.tags || deriveTags(name, description, tools),
      tools,
      preview_steps: derivePreviewSteps(nodes),
      node_count: nodes.filter(isStep).length,
    };
  }));
  return templates.sort((a, b) => a.name.localeCompare(b.name));
}

export async function getLocalTemplateWorkflow(filename: string): Promise<Workflow | null> {
  const match = Object.entries(loaders).find(([path]) => filenameFromPath(path) === filename);
  return match ? templateData(match[1]) : null;
}

// These inputs are supplied by the worker's packaged template fixtures or its
// public example-data manifest. Trust exact paths from shipped definitions,
// never a caller's prefix alone: arbitrary local paths still require uploads.
const curatedInputArtifacts = new Set(CURATED_TEMPLATE_INPUTS);

export function isCuratedTemplateInputArtifact(artifact: LocalInputArtifact): boolean {
  return curatedInputArtifacts.has(`${artifact.kind}:${artifact.path}`);
}
