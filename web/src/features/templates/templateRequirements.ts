// What a template needs before it can run, said on its card: nothing beyond
// the built-in nodes, or the external tools its nodes call.

import type { TFunction } from 'i18next';
import type { ObjectInfo, TemplateInfo } from '../../types';

/** How many tool names a card lists before it says "+N". */
export const SHOWN_TOOLS = 3;

export interface TemplateNeeds {
  /** The distinct external tools the template's node types require, in the order first met. */
  tools: string[];
  builtinOnly: boolean;
}

/**
 * The external tools of the node types a template lists. A type the catalogue
 * does not describe (a structural type such as a subgraph, or a node that is
 * not installed) adds nothing: there is no tool to name for it.
 */
export function templateNeeds(template: Pick<TemplateInfo, 'tools'>, objectInfo: ObjectInfo): TemplateNeeds {
  const tools: string[] = [];
  for (const type of template.tools ?? []) {
    for (const tool of objectInfo[type]?.requires_external_tools ?? []) {
      if (!tools.includes(tool)) tools.push(tool);
    }
  }
  return { tools, builtinOnly: tools.length === 0 };
}

/** The card's line: "Built-in nodes only", or "Needs a, b, c" with "+N" for the rest. */
export function templateNeedsLabel(needs: TemplateNeeds, t: TFunction): string {
  if (needs.builtinOnly) return t('templates.builtinOnly');
  const tools = needs.tools.slice(0, SHOWN_TOOLS).join(', ');
  const more = needs.tools.length - SHOWN_TOOLS;
  return more > 0 ? t('templates.needsToolsMore', { tools, more }) : t('templates.needsTools', { tools });
}

/**
 * A tag as people read it: the node's name when the tag is a node id
 * (bp_blast reads "BLAST Search"), otherwise the tag with underscores as spaces.
 */
export function templateTagLabel(tag: string, objectInfo: ObjectInfo): string {
  return objectInfo[tag]?.display_name || tag.replace(/_/g, ' ');
}
