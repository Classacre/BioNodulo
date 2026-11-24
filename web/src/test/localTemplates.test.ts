import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { getLocalTemplateWorkflow, listLocalTemplates } from '../localTemplates';
import type { Workflow } from '../types';

const templateDir = join(__dirname, '..', '..', '..', 'templates');
const shipped = readdirSync(templateDir).filter(name => name.endsWith('.json')).sort();

function onDisk(filename: string): Workflow {
  return JSON.parse(readFileSync(join(templateDir, filename), 'utf8')) as Workflow;
}

describe('bundled template fallback', () => {
  it('lists every shipped template, sorted by name', async () => {
    const templates = await listLocalTemplates();
    expect(templates.map(template => template.filename).sort()).toEqual(shipped);
    const names = templates.map(template => template.name);
    expect(names).toEqual([...names].sort((a, b) => a.localeCompare(b)));
  });

  it('counts and previews steps only: frames and notes are not steps', async () => {
    const robust = (await listLocalTemplates()).find(template => template.filename === 'robust_designer.json')!;
    const nodes = onDisk('robust_designer.json').nodes;
    expect(nodes.some(node => node.type === 'group')).toBe(true);
    expect(nodes.some(node => node.type === 'note')).toBe(true);
    expect(robust.node_count).toBe(nodes.filter(node => node.type !== 'group' && node.type !== 'note').length);
    const frameTitles = new Set(nodes.filter(node => node.type === 'group').map(node => node.ui?.title));
    expect(robust.preview_steps?.length).toBeGreaterThan(0);
    expect(robust.preview_steps?.filter(step => frameTitles.has(step))).toEqual([]);
  });

  it('opens a shipped template as a copy of its own', async () => {
    const first = await getLocalTemplateWorkflow('fastq_qc_pipeline.json');
    expect(first).toEqual(onDisk('fastq_qc_pipeline.json'));
    first!.nodes.length = 0;
    expect((await getLocalTemplateWorkflow('fastq_qc_pipeline.json'))!.nodes.length).toBeGreaterThan(0);
  });

  it('answers null for a file it does not ship', async () => {
    expect(await getLocalTemplateWorkflow('not_a_template.json')).toBeNull();
    expect(await getLocalTemplateWorkflow('../package.json')).toBeNull();
  });
});
