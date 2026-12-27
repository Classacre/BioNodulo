import type { Workflow, WorkflowEdge, WorkflowNode } from '../../types';

/** The steps of a workflow at every level, and its links, each under a name of its own. */
function namesOf(nodes: readonly WorkflowNode[], edges: readonly WorkflowEdge[], level = '', names = new Set<string>()): Set<string> {
  for (const node of nodes) {
    const name = `${level}/${node.id}`;
    names.add(name);
    const inner = node.type === 'subgraph' ? node.params?.workflow as Partial<Workflow> | null | undefined : null;
    if (Array.isArray(inner?.nodes)) namesOf(inner.nodes, Array.isArray(inner.edges) ? inner.edges : [], name, names);
  }
  for (const { from, to } of edges) if (from && to) names.add(`${level}/${from.node}:${from.output}>${to.node}:${to.input}`);
  return names;
}

/**
 * The steps and links that somebody else in a shared session took out of the
 * open workflows, until a save has gone by without them. The person's own Undo
 * does not bring those back, so the save that would lose them says so and what
 * it replaces is kept as a version (AGENTS.md: the rule stands in two places).
 */
export class TakenByOthers {
  private taken = new Map<string, Set<string>>();

  /** The workflow's room changed it from `before` to `after`. */
  note(id: string, before: Workflow, after: Workflow): void {
    if (before.nodes === after.nodes && before.edges === after.edges) return;
    const left = namesOf(after.nodes, after.edges);
    this.add(id, [...namesOf(before.nodes, before.edges)].filter(name => !left.has(name)));
  }

  private add(id: string, names: readonly string[]): void {
    if (names.length === 0) return;
    const known = this.taken.get(id) ?? new Set<string>();
    for (const name of names) known.add(name);
    this.taken.set(id, known);
  }

  /**
   * Whether a save of this content loses something others took. What it loses
   * is not named again for a later save, unless `giveBack` is called because
   * this one did not go through.
   */
  lostBy(saved: Workflow & { id: string }): { lost: boolean; giveBack: () => void } {
    const known = this.taken.get(saved.id);
    const there = known ? namesOf(saved.nodes, saved.edges) : null;
    const names = known && there ? [...known].filter(name => !there.has(name)) : [];
    for (const name of names) known!.delete(name);
    if (known?.size === 0) this.taken.delete(saved.id);
    return { lost: names.length > 0, giveBack: () => this.add(saved.id, names) };
  }

  retain(openIds: ReadonlySet<string>): void {
    for (const id of this.taken.keys()) if (!openIds.has(id)) this.taken.delete(id);
  }
}
