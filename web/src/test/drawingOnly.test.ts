import { describe, expect, it } from 'vitest';
import { DRAWING_ONLY_TYPES, isDrawingOnly } from '../utils/drawingOnly';
import { hasSteps } from '../commands/context';
import { workflowExecutionPlan } from '../features/runs/runSubmission';
import { checkGraph } from '../features/issues/graphChecks';
import { outlineSections } from '../features/inspector/WorkflowOutline';
import type { CommandContext } from '../commands/context';
import type { Workflow, WorkflowNode } from '../types';

const node = (id: string, type: string): WorkflowNode => ({ id, type, position: [0, 0], params: {} });

describe('nodes that only draw', () => {
  it('are the note, the frame and the reroute dot', () => {
    expect([...DRAWING_ONLY_TYPES].sort()).toEqual(['group', 'note', 'reroute']);
    for (const type of DRAWING_ONLY_TYPES) {
      expect(isDrawingOnly(type)).toBe(true);
      expect(isDrawingOnly(node('x', type))).toBe(true);
    }
    expect(isDrawingOnly('fastp')).toBe(false);
    expect(isDrawingOnly(node('x', 'subgraph'))).toBe(false);
  });

  it('are left out of a run, the Run rule, the graph check and the outline, whichever of them it is', () => {
    const drawings = DRAWING_ONLY_TYPES.map((type, index) => node(`d${index}`, type));
    const workflow = { id: 'wf', name: 'w', nodes: drawings, edges: [] } as unknown as Workflow;
    expect(workflowExecutionPlan(workflow)).toEqual([]);
    const ctx = { services: { getActiveWorkflow: () => workflow } } as unknown as CommandContext;
    expect(hasSteps(ctx)).toBe(false);
    // A drawing with a catalogue entry that has a required input is still not checked.
    const objectInfo = Object.fromEntries(DRAWING_ONLY_TYPES.map(type => [type, {
      id: type, display_name: type, category: 'x', input_types: { required: { text: { type: 'STRING' } } },
    }]));
    expect(checkGraph(workflow, objectInfo as never)).toEqual([]);
    expect(outlineSections(drawings.filter(item => item.type !== 'group'), [])).toEqual([]);
  });

  it('are listed in one place: no other source file keeps a list of its own', async () => {
    const { readFileSync, readdirSync, statSync } = await import('node:fs');
    const { join, relative, resolve } = await import('node:path');
    const root = resolve(process.cwd(), 'src');
    const types = DRAWING_ONLY_TYPES.join('|');
    // `type === 'note'`, `node.type !== 'group'` and the like.
    const compared = new RegExp(`type\\s*[!=]==?\\s*'(${types})'`, 'g');
    // A list literal that starts with two of them: ['note', 'group', ...].
    const listed = new RegExp(`\\[\\s*'(${types})'\\s*,\\s*'(${types})'`);
    // Lists of a different meaning that happen to share two of the types.
    const otherMeaning = new Set([
      // What a node menu or Alt+C can collapse: a note can, a frame and a reroute dot cannot.
      'components/canvas/hooks/useSelectionEdits.ts',
      // The types the catalogue does not describe (a subgraph among them), which need no tool.
      'features/templates/templateRequirements.ts',
    ]);
    const files: string[] = [];
    const walk = (dir: string) => {
      for (const name of readdirSync(dir)) {
        const path = join(dir, name);
        if (statSync(path).isDirectory()) {
          if (name !== 'test' && name !== 'generated') walk(path);
        } else if (/\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name)) {
          files.push(path);
        }
      }
    };
    walk(root);
    const offenders: string[] = [];
    for (const path of files) {
      const file = relative(root, path).replace(/\\/g, '/');
      if (file === 'utils/drawingOnly.ts' || otherMeaning.has(file)) continue;
      readFileSync(path, 'utf8').split('\n').forEach((line, index) => {
        const named = new Set([...line.matchAll(compared)].map(match => match[1]));
        if (named.size >= 2 || listed.test(line)) offenders.push(`${file}:${index + 1}: ${line.trim()}`);
      });
    }
    expect(offenders).toEqual([]);
  });
});
